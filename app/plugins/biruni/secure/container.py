"""Locked databases (*.bgpkg): a GeoPackage cut into one encrypted piece per layer, with users, their
rights and their keys in a manifest signed by the administrator.

File: MAGIC, then records [kind 1 byte][length 8 bytes][payload]:
  M  the manifest (JSON)              S  the administrator's Ed25519 signature of the manifest
  B  an encrypted piece (id + AES-256-GCM ciphertext; its SHA-256 is in the signed manifest)
  C  a user's change set (appended; encrypted with the layer's key, signed by the user)
  A  an activity-log entry (appended; encrypted to the administrator only, signed by its author)
  H  a change set the administrator's save could not apply, kept for later (a user's own view never replays it;
     a program up to 0.6.2 passes over it)
Appended records are chained (each one carries the SHA-256 of the one before it), so a record removed
from the middle is noticed; records cut from the end cannot be noticed offline.

Keys: every layer has its own key, and every protected field (a field hidden from at least one user) has
its own key too, with its values kept in a separate piece. A user's password gives (Argon2id) the key that
opens his own record: his signing key and his user key; the user key opens his grants: the keys of the
layers and fields he may see, and no other. The administrator's record holds the master key, which opens
every key; the recovery key opens the same administrator record."""
import copy
import datetime as dt
import json
import os
import time
import uuid

from . import crypto
from . import gpkg


def _unseal(key, blob, aad=b""):
    """crypto.unseal with the largest size a layer's data may have once decompressed."""
    return crypto.unseal(key, blob, aad, max_size=crypto.MAX_BLOB)


def _unseal_json(key, text, aad=b""):
    return crypto.unseal_json(key, text, aad, max_size=crypto.MAX_META)

MAGIC = b"BIRUNI-LOCKED\x00\x01\x00"
SIG_PREFIX = b"BIRUNI-LOCKED-MANIFEST\x00"
ENV_PREFIX = b"BIRUNI-LOCKED-RECORD\x00"
EXT = ".bgpkg"
RIGHTS = "vaed"  # view, add, edit, delete


class LockError(Exception):
    """code: not_locked, damaged, tampered, wrong_password, disabled, expired, bad_recovery, other_family,
    changed_elsewhere, name_taken."""

    def __init__(self, code, detail=""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _expired(u):
    return u.get("role") != "admin" and bool(u.get("expires")) and u["expires"] < dt.date.today().isoformat()


def norm_rights(r):
    r = set(r or "")
    if r & set("aed"):
        r.add("v")  # adding, editing or deleting implies seeing
    return "".join(ch for ch in RIGHTS if ch in r)


def _now():
    return dt.datetime.now().replace(microsecond=0).isoformat()


def _id(prefix):
    return prefix + uuid.uuid4().hex[:10]


# ---- records ----------------------------------------------------------------------------------------------------
def read_records(path):
    with open(path, "rb") as f:
        data = f.read()
    if not data.startswith(MAGIC):
        raise LockError("not_locked")
    view = memoryview(data)
    i, out = len(MAGIC), []
    while i < len(data):
        kind = bytes(view[i:i + 1])
        n = int.from_bytes(view[i + 1:i + 9], "big")
        if i + 9 + n > len(data):
            if kind not in (b"A", b"C") or not any(k == b"S" for k, _ in out):
                raise LockError("damaged", "cut record")
            break          # a power cut, or a colleague is writing it this moment: never touched by a reader
        out.append((kind, view[i + 9:i + 9 + n]))
        i += 9 + n
    return out


def _record(kind, payload):
    return kind + len(payload).to_bytes(8, "big")


def write_records(path, records, unchanged=None):
    """Writes a whole file next to the target, then replaces it (a crash never leaves half a file). ``unchanged()``
    is asked just before the swap; False: the target is left as it is. -> written or not"""
    tmp = f"{path}.{uuid.uuid4().hex[:6]}.part"
    try:
        with open(tmp, "wb") as f:
            f.write(MAGIC)
            for kind, payload in records:
                f.write(_record(kind, payload))
                f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        if unchanged is not None and not unchanged():
            return False
        os.replace(tmp, path)
        return True
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def tail_hash(path):
    """The hash the next appended record must point to: the last appended record's, or the manifest's."""
    head, last = b"", None
    with open(path, "rb") as f:
        if f.read(len(MAGIC)) != MAGIC:
            raise LockError("not_locked")
        while True:
            h = f.read(9)
            if len(h) < 9:
                break
            kind, n = h[:1], int.from_bytes(h[1:], "big")
            if kind in (b"M", b"S"):
                head += f.read(n)
            elif kind in (b"C", b"A"):
                last = f.read(n)
            else:
                f.seek(n, 1)
    return crypto.sha256(last if last is not None else head)


def _whole_end(path):
    """(where the whole records end, the size of the file)"""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        pos = len(MAGIC)
        while pos < size:
            f.seek(pos)
            h = f.read(9)
            n = int.from_bytes(h[1:], "big")
            if len(h) < 9 or pos + 9 + n > size:
                break
            pos += 9 + n
    return pos, size


def set_aside_cut(path, wait=2.0):
    """Before a record is added: the half record a power cut left at the end goes to a file beside, else everything
    added after it would be unreadable. A file that still grows is being written by a colleague. -> that file, or nothing"""
    end, size = _whole_end(path)
    if end == size:
        return ""
    time.sleep(wait)
    if os.path.getsize(path) != size:
        raise LockError("changed_elsewhere")
    saved = f"{path}.{uuid.uuid4().hex[:8]}.cut"
    with open(path, "r+b") as f:
        f.seek(end)
        with open(saved, "xb") as backup:
            backup.write(f.read())
            backup.flush()
            os.fsync(backup.fileno())
        f.truncate(end)
        f.flush()
        os.fsync(f.fileno())
    from qgis.core import Qgis, QgsMessageLog
    from ..i18n import tr
    QgsMessageLog.logMessage(tr("An incomplete final record was saved separately in {path}.").format(path=saved),
                             "Biruni", Qgis.MessageLevel.Warning)
    return saved


def append_record(path, kind, payload):
    with open(path, "ab") as f:
        f.write(_record(kind, payload))
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())


def blob_record(bid, ct):
    b = bid.encode("ascii")
    return len(b).to_bytes(2, "big") + b + bytes(ct)


def lookup(family, name):
    return crypto.sha256(f"biruni-user|{family}|{str(name).strip().casefold()}".encode("utf-8"))[:32]


def _aad(family, *parts):
    return "|".join((family,) + tuple(str(p) for p in parts)).encode("utf-8")


def is_locked_file(path):
    try:
        with open(path, "rb") as f:
            return f.read(len(MAGIC)) == MAGIC
    except OSError:
        return False


# ---- a locked file as read from disk --------------------------------------------------------------------------
class LockedFile:
    def __init__(self, path):
        self.path = path
        self.manifest_bytes, self.signature, self.blobs, self.appended = None, b"", {}, []
        self.held = []
        for kind, payload in read_records(path):
            if kind == b"M":
                self.manifest_bytes = bytes(payload)
            elif kind == b"S":
                self.signature = bytes(payload)
            elif kind == b"B":
                n = int.from_bytes(payload[:2], "big")
                self.blobs[bytes(payload[2:2 + n]).decode("ascii")] = payload[2 + n:]
            elif kind in (b"C", b"A"):
                self.appended.append((kind, bytes(payload)))
            elif kind == b"H":
                self.held.append(bytes(payload))
        if self.manifest_bytes is None:
            raise LockError("damaged", "no manifest")
        try:
            self.manifest = json.loads(self.manifest_bytes.decode("utf-8"))
            self.family = self.manifest["family"]
        except (ValueError, KeyError) as e:
            raise LockError("damaged", "manifest") from e
        if self.manifest.get("kind") != "database":
            raise LockError("not_locked")

    @property
    def admin_pub(self):
        return crypto.unb64(self.manifest["admin_pub"])

    def signature_ok(self):
        return crypto.verify(self.admin_pub, self.signature, SIG_PREFIX + self.manifest_bytes)

    def head_hash(self):
        return crypto.sha256(self.manifest_bytes + self.signature)

    def users(self):
        return {u["uid"]: u for u in self.manifest["users"]}

    def all_records(self):
        """Every record as it is in the file, to write it again elsewhere."""
        return ([(b"M", self.manifest_bytes), (b"S", self.signature)]
                + [(b"B", blob_record(bid, ct)) for bid, ct in self.blobs.items()]
                + [(b"H", p) for p in self.held] + self.appended)

    def change_sets(self):
        """[(envelope, payload)] of the change sets: those held from earlier saves, then the appended ones."""
        out = []
        for payload in self.held + [p for k, p in self.appended if k == b"C"]:
            try:
                env = json.loads(payload.decode("utf-8"))
            except ValueError:
                continue
            if isinstance(env, dict):
                out.append((env, payload))
        return out

    def records(self):
        """[(kind, envelope, chain_ok)] of the appended records, in file order."""
        expect, out = self.head_hash(), []
        for kind, payload in self.appended:
            try:
                env = json.loads(payload.decode("utf-8"))
            except ValueError:
                out.append((kind, None, False))
                expect = crypto.sha256(payload)
                continue
            out.append((kind, env, env.get("prev") == expect))
            expect = crypto.sha256(payload)
        return out

    def record_signature_ok(self, env, users=None):
        u = (self.users() if users is None else users).get(env.get("uid"))
        if not u or not u.get("pub"):
            return False
        body = {k: v for k, v in env.items() if k != "sig"}
        return crypto.verify(crypto.unb64(u["pub"]), crypto.unb64(env.get("sig", "")),
                             ENV_PREFIX + crypto.canonical(body))

    def blob(self, bid, expected_hash):
        ct = self.blobs.get(bid)
        if ct is None:
            raise LockError("damaged", f"missing piece {bid}")
        if crypto.sha256(ct) != expected_hash:
            raise LockError("tampered", f"piece {bid} changed")
        return ct

    def _check_signature(self):
        if not self.signature_ok():
            raise LockError("tampered", "manifest signature")

    # ---- opening -----------------------------------------------------------------------------------------
    def unlock(self, name, password, today=None):
        self._check_signature()
        want = lookup(self.family, name)
        rec = next((u for u in self.manifest["users"] if u.get("lookup") == want), None)
        if rec is None:
            crypto.derive(password, crypto.new_kdf())  # the same delay as a real attempt
            raise LockError("wrong_password")
        if rec.get("disabled") or not rec.get("wrap"):
            raise LockError("disabled")
        kek = crypto.derive(password, rec["kdf"])
        try:
            wrap = _unseal_json(kek, rec["wrap"], _aad(self.family, "wrap", rec["uid"]))
        except crypto.CryptoError as e:
            raise LockError("wrong_password") from e
        if wrap.get("admin_pub") != self.manifest["admin_pub"]:
            raise LockError("tampered", "administrator key replaced")
        if rec.get("expires") and rec.get("role") != "admin":
            day = today or dt.date.today()
            if day.isoformat() > rec["expires"]:
                raise LockError("expired", rec["expires"])
        return Session(self, rec, wrap)

    def recover(self, code):
        """The administrator's session from the recovery key (then set a new administrator password)."""
        self._check_signature()
        try:
            key = crypto.recovery_key(code, self.family)
            wrap = _unseal_json(key, self.manifest["recovery"]["wrap"], _aad(self.family, "recovery"))
        except (crypto.CryptoError, KeyError) as e:
            raise LockError("bad_recovery") from e
        if wrap.get("admin_pub") != self.manifest["admin_pub"]:
            raise LockError("tampered", "administrator key replaced")
        rec = self.users()[wrap["uid"]]
        s = Session(self, rec, wrap)
        s.recovered = True
        return s


class MountedLayer:
    def __init__(self, lid, name, path, rights, geom="", hidden=0):
        self.lid, self.name, self.path, self.rights, self.geom, self.hidden = lid, name, path, rights, geom, hidden
        self.base = None  # (users) the layer as it was at the last save, to find what changed
        self.hash0 = crypto.sha256(gpkg.mem_read(path))

    @property
    def uri(self):
        return f"{self.path}|layername={self.name}"


# ---- an opened file --------------------------------------------------------------------------------------------
class Session:
    def __init__(self, lf, rec, wrap):
        self.lf, self.path, self.family = lf, lf.path, lf.family
        self.uid, self.name, self.role = rec["uid"], wrap.get("name", ""), rec.get("role", "user")
        self.is_admin = self.role == "admin"
        self.seed = crypto.unb64(wrap["seed"])
        self.uk = b"" if self.is_admin else crypto.unb64(wrap["uk"])
        self.recovered = False
        self.folder = gpkg.private_name()
        self.mounted = {}  # lid -> MountedLayer
        self.audit_import = []
        self.model_dirty = False
        self.closed = False
        self.can = {"export": True, "print": True, "copy": True}
        if self.is_admin:
            self.mk = crypto.unb64(wrap["mk"])
            self.box_priv = crypto.unb64(wrap["box_priv"])
            self.m = copy.deepcopy(lf.manifest)
            self.akeys = _unseal_json(self.mk, self.m["admin_keys"], _aad(self.family, "admin"))
            self.keys = {lid: crypto.unb64(v["key"]) for lid, v in self.akeys["layers"].items()}
            self.rights = {lid: RIGHTS for lid in self.keys}
        else:
            self.m = lf.manifest
            grants = _unseal_json(self.uk, rec["grants"], _aad(self.family, "grants", self.uid)) \
                if rec.get("grants") else {"keys": {}, "fkeys": {}}
            self.keys = {lid: crypto.unb64(k) for lid, k in grants.get("keys", {}).items()}
            self.fkeys = {lid: {f: crypto.unb64(k) for f, k in d.items()} for lid, d in grants.get("fkeys", {}).items()}
            self.rights = {lid: norm_rights(r) for lid, r in (rec.get("rights") or {}).items()
                           if "v" in norm_rights(r) and lid in self.keys}
            self.can.update({k: bool(v) for k, v in (rec.get("can") or {}).items()})
            self.hidden = rec.get("hidden") or {}
            self.expires = rec.get("expires", "")
        gpkg.hold_memory_temp()

    # ---- what this user sees ----------------------------------------------------------------------------
    def _layer_entry(self, lid):
        return next(x for x in self.lf.manifest["layers"] if x["id"] == lid)

    def layers(self):
        """[{id, name, geom, count, fields, rights}] of the layers this session can open."""
        out = []
        for x in self.lf.manifest["layers"]:
            lid = x["id"]
            if lid not in self.keys or lid not in self.rights:
                continue
            meta = _unseal_json(self.keys[lid], x["meta"], _aad(self.family, "meta", lid))
            fields = list(meta.get("fields", []))
            if self.is_admin:
                fields += [n for n in self.akeys["layers"][lid].get("protected", []) if n not in fields]
            out.append({"id": lid, "name": meta["name"], "geom": meta.get("geom", ""), "count": meta.get("count", 0),
                        "fields": fields, "rights": self.rights[lid]})
        return out

    def can_decrypt(self, lid):
        """True when this session's keys open the layer's piece (the crypto check, not the rights list)."""
        key = self.keys.get(lid)
        if key is None:
            return False
        x = next((y for y in self.lf.manifest["layers"] if y["id"] == lid), None)
        if x is None:
            return False
        try:
            _unseal(key, self.lf.blob(x["blob"], x["hash"]), _aad(self.family, "blob", x["blob"]))
            return True
        except crypto.CryptoError:
            return False

    def _field_payloads(self, lid, x):
        out = {}
        for fe in x.get("fields", []):
            key = None
            if self.is_admin:
                key = next((crypto.unb64(v["key"]) for v in self.akeys.get("fields", {}).get(lid, {}).values()
                            if v["id"] == fe["id"]), None)
            else:
                k = self.fkeys.get(lid, {}).get(fe["id"])
                key = k
            if key is None:
                continue
            payload = json.loads(_unseal(key, self.lf.blob(fe["blob"], fe["hash"]),
                                               _aad(self.family, "blob", fe["blob"])).decode("utf-8"))
            out[payload["name"]] = payload
        return out

    def _materialize(self, lid, folder):
        """The layer decrypted into memory, with the protected fields this session may see put back."""
        x = self._layer_entry(lid)
        data = _unseal(self.keys[lid], self.lf.blob(x["blob"], x["hash"]), _aad(self.family, "blob", x["blob"]))
        meta = _unseal_json(self.keys[lid], x["meta"], _aad(self.family, "meta", lid))
        path = gpkg.new_path(folder, meta["name"])
        gpkg.mem_write(path, data)
        del data
        fields = self._field_payloads(lid, x)
        gpkg.join_fields(path, meta["name"], fields)
        return path, meta

    def mount(self):
        """Every layer this session may see, decrypted into memory (GDAL /vsimem/): [MountedLayer]."""
        for x in self.lf.manifest["layers"]:
            lid = x["id"]
            if lid in self.mounted or lid not in self.rights:
                continue
            path, meta = self._materialize(lid, self.folder)
            hidden = 0
            if not self.is_admin:
                hidden = len([f for f in self.hidden.get(lid, [])])
                self._apply_own_changes(lid, path, meta["name"])
            ml = MountedLayer(lid, meta["name"], path, self.rights[lid], meta.get("geom", ""), hidden)
            if not self.is_admin:
                ml.base = gpkg.copy_mem(path, self.folder, "base_" + meta["name"])
            self.mounted[lid] = ml
        return list(self.mounted.values())

    def _apply_own_changes(self, lid, path, name):
        """A user sees his own changes not yet merged by the administrator."""
        users = self.lf.users()
        fid_map = {}
        for kind, env, _ in self.lf.records():
            if kind != b"C" or not env or env.get("uid") != self.uid or env.get("lid") != lid:
                continue
            if not self.lf.record_signature_ok(env, users):
                continue
            try:
                changes = _unseal_json(self.keys[lid], env["ct"], _aad(self.family, "changes", lid, self.uid))
            except crypto.CryptoError:
                continue
            gpkg.apply(path, name, changes, fid_map)

    # ---- appended records -------------------------------------------------------------------------------
    def _append(self, kind, body):
        set_aside_cut(self.path)
        body["uid"] = self.uid
        body["t"] = int(time.time())
        body["prev"] = tail_hash(self.path)
        body["sig"] = crypto.b64(crypto.sign(self.seed, ENV_PREFIX + crypto.canonical(body)))
        append_record(self.path, kind, crypto.canonical(body))

    def log(self, action, details=None):
        """An activity-log entry, signed by this user and readable by the administrator only."""
        entry = {"action": action, "name": self.name, "details": details or {}}
        eph, ct = crypto.box_seal(crypto.unb64(self.lf.manifest["box_pub"]), crypto.canonical(entry),
                                  _aad(self.family, "audit"))
        try:
            self._append(b"A", {"type": "audit", "eph": crypto.b64(eph), "ct": crypto.b64(ct)})
        except OSError:
            pass  # a read-only copy (a CD, a protected share): it still opens

    def changed_layers(self):
        return [ml for ml in self.mounted.values() if crypto.sha256(gpkg.mem_read(ml.path)) != ml.hash0]

    def save(self):
        """Users: what changed since the last save becomes a signed change set appended to the file.
        Administrator: a new version of the file (see AdminSession.save). Returns a summary."""
        if self.is_admin:
            return self._admin_save()
        out = []
        changed = self.changed_layers()
        if not changed:
            return out
        keys, newer = self._keys_now()
        for ml in changed:
            changes = gpkg.diff(ml.base, ml.path, ml.name)
            if gpkg.is_empty(changes):
                ml.hash0 = crypto.sha256(gpkg.mem_read(ml.path))
                continue
            # reopen: the file no longer takes this session's keys. The change is stored all the same (it exists
            # nowhere else); the administrator, who keeps the old keys, decides about it.
            reopen = keys is None or ml.lid not in keys
            key = self.keys[ml.lid] if reopen else keys[ml.lid]
            ct = crypto.seal_json(key, changes, _aad(self.family, "changes", ml.lid, self.uid))
            self._append(b"C", {"type": "changes", "lid": ml.lid, "id": uuid.uuid4().hex,
                                "base": self.lf.manifest["version"], "ct": ct})
            counts = {k: len(changes[k]) for k in ("adds", "edits", "deletes")}
            refused = [op for op, r in (("adds", "a"), ("edits", "e"), ("deletes", "d"))
                       if counts[op] and r not in ml.rights]
            out.append({"lid": ml.lid, "layer": ml.name, **counts, "not_allowed": refused, "reopen": reopen,
                        "newer": newer})
            gpkg.mem_wipe(ml.base)
            ml.base = gpkg.copy_mem(ml.path, self.folder, "base_" + ml.name)
            ml.hash0 = crypto.sha256(gpkg.mem_read(ml.path))
        if out:
            self.log("save", {"layers": [{k: v for k, v in o.items() if k not in ("lid", "reopen", "newer")}
                                         for o in out]})
            if not newer:  # else what is in memory stays what this session opened
                self.lf = LockedFile(self.path)
        return out

    def _keys_now(self):
        """(the layer keys the file on the disk gives this user, whether the administrator saved since it was opened).
        The keys are None when this session can no longer write: a new password, disabled, removed or expired."""
        fresh = LockedFile(self.path)
        if fresh.family != self.family:
            raise LockError("changed_elsewhere")
        if fresh.manifest_bytes == self.lf.manifest_bytes:
            return dict(self.keys), False
        if not fresh.signature_ok() or fresh.manifest["admin_pub"] != self.lf.manifest["admin_pub"]:
            raise LockError("tampered", "manifest signature")
        rec = fresh.users().get(self.uid)
        if (rec is None or rec.get("disabled") or not rec.get("grants") or _expired(rec)
                or rec.get("pub") != crypto.b64(crypto.public_key(self.seed))):
            return None, True
        try:
            grants = _unseal_json(self.uk, rec["grants"], _aad(self.family, "grants", self.uid))
        except crypto.CryptoError:
            return None, True
        return {lid: crypto.unb64(k) for lid, k in grants.get("keys", {}).items()}, True

    def save_elsewhere(self, path):
        """When the file cannot be written (a share gone, read only, full): the file as it was opened is written to
        ``path`` and the unsaved work is saved there. Every later save goes there too."""
        old, old_lf = self.path, self.lf
        write_records(path, old_lf.all_records())
        self.path = path
        try:
            self.lf = LockedFile(path)
            return self.save()
        except BaseException:
            self.path, self.lf = old, old_lf
            raise

    def close(self):
        if self.closed:
            return
        self.closed = True
        for ml in self.mounted.values():
            gpkg.mem_wipe(ml.path)
            if ml.base:
                gpkg.mem_wipe(ml.base)
        gpkg.wipe_folder(self.folder)
        self.mounted.clear()
        self.keys = {}
        self.seed = self.uk = b""
        if self.is_admin:
            self.mk = self.box_priv = b""
        gpkg.release_memory_temp()

    # ======================================================================================================
    # the administrator
    # ======================================================================================================
    def _need_admin(self):
        if not self.is_admin:
            raise PermissionError("administrator only")

    def users(self):
        """[{uid, name, role, disabled, expires, can, rights {lid: 'vaed'}, hidden {lid: [field names]}}]"""
        self._need_admin()
        names = {}
        for lid, fields in self.akeys.get("fields", {}).items():
            for fname, v in fields.items():
                names[(lid, v["id"])] = fname
        out = []
        for u in self.m["users"]:
            out.append({"uid": u["uid"], "name": self.akeys["users"].get(u["uid"], {}).get("name", "?"),
                        "role": u.get("role", "user"), "disabled": bool(u.get("disabled")),
                        "expires": u.get("expires", ""), "can": dict(u.get("can") or {}),
                        "rights": {lid: norm_rights(r) for lid, r in (u.get("rights") or {}).items()},
                        "hidden": {lid: [names.get((lid, f), f) for f in fl] for lid, fl in (u.get("hidden") or {}).items()},
                        "fingerprint": crypto.fingerprint(crypto.unb64(u["pub"])) if u.get("pub") else ""})
        return out

    def _user(self, uid):
        return next(u for u in self.m["users"] if u["uid"] == uid)

    def _set_password(self, rec, password, extra):
        kdf = crypto.new_kdf()
        kek = crypto.derive(password, kdf)
        rec["kdf"] = kdf
        rec["wrap"] = crypto.seal_json(kek, extra, _aad(self.family, "wrap", rec["uid"]))

    def add_user(self, name, password, rights=None, can=None, expires=""):
        self._need_admin()
        key = lookup(self.family, name)
        if any(u.get("lookup") == key for u in self.m["users"]):
            raise LockError("name_taken", name)
        uid = _id("u")
        seed, uk = os.urandom(32), crypto.random_key()
        rec = {"uid": uid, "lookup": key, "role": "user", "pub": crypto.b64(crypto.public_key(seed)),
               "rights": {lid: norm_rights(r) for lid, r in (rights or {}).items()}, "hidden": {},
               "can": {"export": False, "print": True, "copy": False, **(can or {})}, "expires": expires or "",
               "disabled": False}
        self._set_password(rec, password, {"uid": uid, "name": name.strip(), "seed": crypto.b64(seed),
                                           "uk": crypto.b64(uk), "admin_pub": self.m["admin_pub"]})
        self.m["users"].append(rec)
        self.akeys["users"][uid] = {"name": name.strip(), "uk": crypto.b64(uk)}
        self.model_dirty = True
        return uid

    def reset_password(self, uid, password):
        """A new password (and a new signing key and user key) for a user; for the administrator, a new
        administrator password (the administrator's key stays the same)."""
        self._need_admin()
        rec = self._user(uid)
        name = self.akeys["users"][uid]["name"]
        if rec.get("role") == "admin":
            self._set_password(rec, password, {"uid": uid, "name": name, "seed": crypto.b64(self.seed),
                                               "mk": crypto.b64(self.mk), "box_priv": crypto.b64(self.box_priv),
                                               "admin_pub": self.m["admin_pub"]})
        else:
            seed, uk = os.urandom(32), crypto.random_key()
            if rec.get("pub"):  # work signed before the reset can still be checked
                self.akeys.setdefault("old_pubs", {}).setdefault(uid, []).append(rec["pub"])
            rec["pub"] = crypto.b64(crypto.public_key(seed))
            self._set_password(rec, password, {"uid": uid, "name": name, "seed": crypto.b64(seed),
                                               "uk": crypto.b64(uk), "admin_pub": self.m["admin_pub"]})
            self.akeys["users"][uid]["uk"] = crypto.b64(uk)
            rec["disabled"] = False
        self.model_dirty = True

    def set_rights(self, uid, lid, rights):
        self._need_admin()
        self._user(uid).setdefault("rights", {})[lid] = norm_rights(rights)
        self.model_dirty = True

    def set_hidden(self, uid, lid, field_names):
        """Fields of a layer this user must not see. Their values move into pieces of their own, each with its
        own key, which this user does not receive."""
        self._need_admin()
        fields = self.akeys.setdefault("fields", {}).setdefault(lid, {})
        ids = []
        for n in field_names:
            if n not in fields:
                fields[n] = {"id": _id("f"), "key": crypto.b64(crypto.random_key()), "viewers": []}
            ids.append(fields[n]["id"])
        self._user(uid).setdefault("hidden", {})[lid] = ids
        self.model_dirty = True

    def set_can(self, uid, **flags):
        self._need_admin()
        self._user(uid).setdefault("can", {}).update({k: bool(v) for k, v in flags.items()})
        self.model_dirty = True

    def set_expiry(self, uid, date_text):
        self._need_admin()
        self._user(uid)["expires"] = date_text or ""
        self.model_dirty = True

    def disable(self, uid):
        """The user's record keeps its name but loses its keys: newer versions of the file no longer open
        for him (copies he already has still do)."""
        self._need_admin()
        rec = self._user(uid)
        if rec.get("role") == "admin":
            raise PermissionError("the administrator cannot be disabled")
        rec["disabled"] = True
        rec["wrap"] = rec["grants"] = None
        self.model_dirty = True

    def remove_user(self, uid):
        self._need_admin()
        rec = self._user(uid)
        if rec.get("role") == "admin":
            raise PermissionError("the administrator cannot be removed")
        if rec.get("pub"):  # work already sent is still known to be the user's
            self.akeys.setdefault("old_pubs", {}).setdefault(uid, []).append(rec["pub"])
        self.m["users"] = [u for u in self.m["users"] if u["uid"] != uid]
        self.model_dirty = True

    def dirty(self):
        return self.model_dirty or bool(self.changed_layers()) or bool(self.audit_import)

    # ---- who sees what -----------------------------------------------------------------------------------
    def _active_users(self):
        return [u for u in self.m["users"] if not u.get("disabled") and u.get("wrap")
                and not _expired(u)]

    def _viewers(self, lid):
        return sorted(u["uid"] for u in self._active_users()
                      if u.get("role") == "admin" or "v" in norm_rights((u.get("rights") or {}).get(lid)))

    def _protected(self, lid):
        """Fields of a layer hidden from at least one user who sees the layer."""
        by_id = {v["id"]: n for n, v in self.akeys.get("fields", {}).get(lid, {}).items()}
        out = set()
        for u in self._active_users():
            if u.get("role") != "admin" and "v" in norm_rights((u.get("rights") or {}).get(lid)):
                out.update(by_id[f] for f in (u.get("hidden") or {}).get(lid, []) if f in by_id)
        return sorted(out)

    def _field_viewers(self, lid, fid_):
        return sorted(u["uid"] for u in self._active_users()
                      if u.get("role") == "admin" or ("v" in norm_rights((u.get("rights") or {}).get(lid))
                                                      and fid_ not in (u.get("hidden") or {}).get(lid, [])))

    # ---- saving a new version ------------------------------------------------------------------------------
    def _admin_save(self):
        self._need_admin()
        set_aside_cut(self.path)
        fresh = LockedFile(self.path)
        if fresh.manifest_bytes != self.lf.manifest_bytes:
            raise LockError("changed_elsewhere")
        self.lf = fresh
        report = self.merge(None) if self.pending(fresh) else None
        # a write that fails must leave the session able to try again
        before = copy.deepcopy(self.akeys), dict(self.keys), copy.deepcopy(self.m)
        try:
            self._write_version(fresh)
        except BaseException:
            self.akeys, self.keys, self.m = before
            raise
        return report

    def _write_version(self, fresh):
        m = self.m
        old_layers = {x["id"]: x for x in fresh.manifest["layers"]}
        new_layers, blobs = [], {}
        changed_paths = {ml.lid for ml in self.changed_layers()}
        for x in old_layers.values():
            lid = x["id"]
            info = self.akeys["layers"][lid]
            viewers = self._viewers(lid)
            rotate = any(u not in viewers for u in info.get("viewers", []))
            protected = self._protected(lid)
            fields = self.akeys.setdefault("fields", {}).setdefault(lid, {})
            frot = False
            for n in protected:
                fv = self._field_viewers(lid, fields[n]["id"])
                if any(u not in fv for u in fields[n].get("viewers", [])) or rotate:
                    frot = True
            redo = lid in changed_paths or rotate or frot or protected != info.get("protected", [])
            if not redo:
                entry = dict(x)
                blobs[x["blob"]] = fresh.blob(x["blob"], x["hash"])
                for fe in x.get("fields", []):
                    blobs[fe["blob"]] = fresh.blob(fe["blob"], fe["hash"])
                new_layers.append(entry)
                info["viewers"] = viewers
                continue
            ml = self.mounted.get(lid)
            if ml is not None:
                plain, name = gpkg.mem_read(ml.path), ml.name
            else:
                path, meta = self._materialize(lid, self.folder)
                plain, name = gpkg.mem_read(path), meta["name"]
                gpkg.mem_wipe(path)
            main, split = gpkg.strip_fields(plain, name, protected)
            del plain
            if rotate:  # change sets sealed with the old key are still opened at merge
                self.akeys.setdefault("old_keys", {}).setdefault(lid, []).append(info["key"])
                info["key"] = crypto.b64(crypto.random_key())
                self.keys[lid] = crypto.unb64(info["key"])
            key = self.keys[lid]
            tmp = gpkg.new_path(self.folder, "count")
            gpkg.mem_write(tmp, main)
            count, fnames = gpkg.feature_count(tmp, name), gpkg.field_names(tmp, name)
            geom = gpkg.list_layers(tmp)[0][1] if gpkg.list_layers(tmp) else ""
            gpkg.mem_wipe(tmp)
            bid = "L" + lid
            blobs[bid] = crypto.seal(key, main, _aad(self.family, "blob", bid), compress=True)
            entry = {"id": lid, "blob": bid, "hash": crypto.sha256(blobs[bid]),
                     "meta": crypto.seal_json(key, {"name": name, "geom": geom, "count": count, "fields": fnames},
                                              _aad(self.family, "meta", lid)), "fields": []}
            for n in protected:
                fe = fields[n]
                fv = self._field_viewers(lid, fe["id"])
                if any(u not in fv for u in fe.get("viewers", [])) or rotate:
                    fe["key"] = crypto.b64(crypto.random_key())
                fe["viewers"] = fv
                fbid = f"F{lid}.{fe['id']}"
                payload = {"name": n, **split.get(n, {"def": {"type": 4}, "values": {}})}
                blobs[fbid] = crypto.seal(crypto.unb64(fe["key"]), crypto.canonical(payload),
                                          _aad(self.family, "blob", fbid), compress=True)
                entry["fields"].append({"id": fe["id"], "blob": fbid, "hash": crypto.sha256(blobs[fbid])})
            info["protected"] = protected
            info["viewers"] = viewers
            new_layers.append(entry)
        m["layers"] = new_layers
        # every user's grants: the keys of what he may see, nothing else
        for u in m["users"]:
            if _expired(u):
                u["grants"] = None
                continue
            if u.get("role") == "admin" or u.get("disabled") or not u.get("wrap"):
                continue
            uk = crypto.unb64(self.akeys["users"][u["uid"]]["uk"])
            keys, fkeys = {}, {}
            for x in new_layers:
                lid = x["id"]
                if "v" not in norm_rights((u.get("rights") or {}).get(lid)):
                    continue
                keys[lid] = self.akeys["layers"][lid]["key"]
                hidden = set((u.get("hidden") or {}).get(lid, []))
                for fe in x.get("fields", []):
                    if fe["id"] not in hidden:
                        fkeys.setdefault(lid, {})[fe["id"]] = next(
                            v["key"] for v in self.akeys["fields"][lid].values() if v["id"] == fe["id"])
            u["grants"] = crypto.seal_json(uk, {"keys": keys, "fkeys": fkeys}, _aad(self.family, "grants", u["uid"]))
        # users add to the file while this runs: what arrived is carried into the new one, not replaced away
        version = int(m.get("version", 1)) + 1
        for _ in range(8):
            size = os.path.getsize(self.path)
            late = LockedFile(self.path)
            if late.manifest_bytes != fresh.manifest_bytes:
                raise LockError("changed_elsewhere")
            self._collect_audit(late)
            # the activity log, folded into a piece only the administrator opens
            archive = self.read_audit()
            akey = crypto.hkdf(self.mk, self.family.encode("ascii"), b"biruni-locked-archive")
            blobs["AUDIT"] = crypto.seal(akey, crypto.canonical({"entries": archive}),
                                         _aad(self.family, "blob", "AUDIT"), compress=True)
            m["archive"] = {"blob": "AUDIT", "hash": crypto.sha256(blobs["AUDIT"])}
            m["version"] = version
            m["saved"] = _now()
            m["admin_keys"] = crypto.seal_json(self.mk, self.akeys, _aad(self.family, "admin"))
            if self._write(self.path, m, blobs, self._carried(late), lambda: os.path.getsize(self.path) == size):
                break
        else:
            raise LockError("changed_elsewhere")
        self.lf = LockedFile(self.path)
        self.m = copy.deepcopy(self.lf.manifest)
        self.audit_import = []
        self.model_dirty = False
        for ml in self.mounted.values():
            ml.hash0 = crypto.sha256(gpkg.mem_read(ml.path))

    def _carried(self, lf):
        """The change sets that go into the new file: those not looked at yet stay as they are, those with something
        refused are held."""
        out, held = [], set()
        users, src_users = self.users_now(), lf.users()
        for env, payload in lf.change_sets():
            key = self._record_key(lf, env, users, src_users)[0]
            if key in self.akeys.get("refused", {}):
                if key not in held:
                    held.add(key)
                    out.append((b"H", payload))
            elif key not in self.akeys.get("merged", []):
                out.append((b"C", payload))
        return out

    def _write(self, path, m, blobs, extra=(), unchanged=None):
        mb = crypto.canonical(m)
        sig = crypto.sign(self.seed, SIG_PREFIX + mb)
        records = [(b"M", mb), (b"S", sig)] + [(b"B", blob_record(bid, ct)) for bid, ct in blobs.items()]
        return write_records(path, records + list(extra), unchanged)

    # ---- the activity log ----------------------------------------------------------------------------------
    def _archive(self, lf=None):
        lf = lf or self.lf
        a = lf.manifest.get("archive")
        if not a or not self.is_admin:
            return []
        akey = crypto.hkdf(self.mk, self.family.encode("ascii"), b"biruni-locked-archive")
        try:
            return json.loads(_unseal(akey, lf.blob(a["blob"], a["hash"]),
                                            _aad(self.family, "blob", "AUDIT")).decode("utf-8"))["entries"]
        except (crypto.CryptoError, LockError, KeyError, ValueError):
            return []

    def _audit_entries(self, lf):
        users = lf.users()
        out = []
        for kind, env, chain_ok in lf.records():
            if kind != b"A" or not env:
                continue
            signed = lf.record_signature_ok(env, users)
            try:
                entry = json.loads(crypto.box_open(self.box_priv, crypto.unb64(env["eph"]), crypto.unb64(env["ct"]),
                                                   _aad(self.family, "audit")).decode("utf-8"))
            except (crypto.CryptoError, KeyError, ValueError):
                entry = {"action": "unreadable", "details": {}}
            name = self.akeys["users"].get(env.get("uid"), {}).get("name", entry.get("name", "?"))
            out.append({"t": env.get("t", 0), "uid": env.get("uid"), "user": name, "action": entry.get("action"),
                        "details": entry.get("details", {}), "signed": signed, "chain": chain_ok,
                        "sig": env.get("sig", "")[:24]})
        return out

    def _collect_audit(self, lf):
        seen = {e.get("sig") for e in self.audit_import}
        for e in self._audit_entries(lf):
            if e["sig"] not in seen:
                self.audit_import.append(e)
                seen.add(e["sig"])

    def read_audit(self):
        """Every activity entry: those archived by earlier saves, then the ones appended since, with whether
        their signature and their place in the chain are intact."""
        self._need_admin()
        out = list(self._archive(self.lf))
        seen = {e.get("sig") for e in out}
        for e in self._audit_entries(LockedFile(self.path)) + self.audit_import:
            if e["sig"] not in seen:
                out.append(e)
                seen.add(e["sig"])
        return sorted(out, key=lambda e: e.get("t", 0))

    # ---- merging returned copies -----------------------------------------------------------------------------
    def users_now(self):
        return {u["uid"]: u for u in self.m["users"]}

    def _record_key(self, src, env, users, src_users):
        """(the name a change set is remembered by, signed with a password since reset, signature good or not)"""
        rid, uid = str(env.get("id")), env.get("uid")
        if src.record_signature_ok(env, users):
            return rid, False, True
        pubs = [(src_users.get(uid) or {}).get("pub")] + self.akeys.get("old_pubs", {}).get(uid, [])
        for pub in pubs:
            if pub and src.record_signature_ok(env, {uid: {"pub": pub}}):
                cur = users.get(uid)
                return rid, bool(cur) and cur.get("pub") != pub, True
        # a forged or damaged one never takes the place of the real record of the same id
        return f"{rid}!{crypto.sha256(str(env.get('sig')).encode('utf-8'))[:16]}", False, False

    def pending(self, lf=None):
        """The change sets of the file (or of ``lf``) nobody has looked at yet."""
        self._need_admin()
        lf = lf or self.lf
        users, src_users = self.users_now(), lf.users()
        seen = set(self.akeys.get("merged", [])) | set(self.akeys.get("refused", {}))
        return [env for env, _ in lf.change_sets() if self._record_key(lf, env, users, src_users)[0] not in seen]

    def _open_changes(self, src_akeys, env):
        """The change set, opened with the key of the copy, of the file as it is now, or of an earlier version."""
        lid, uid = env.get("lid"), env.get("uid")
        keys = [(src_akeys["layers"].get(lid) or {}).get("key"), (self.akeys["layers"].get(lid) or {}).get("key")]
        keys += self.akeys.get("old_keys", {}).get(lid, [])[::-1]
        for k in dict.fromkeys(k for k in keys if k):
            try:
                return _unseal_json(crypto.unb64(k), env["ct"], _aad(self.family, "changes", lid, uid))
            except (crypto.CryptoError, KeyError):
                continue
        return None

    def merge(self, path=None, retry=None):
        """Verifies every change set of a returned copy (or of this file, path=None) against its author's
        signature and rights, applies the allowed changes to the layers in memory, and reports the rest.
        What is refused stays to be applied later: ``retry`` (the default when a file is chosen) looks at it again,
        with the rights as they are now. Save afterwards to write. Returns a list of {user, layer, op, count, ok,
        reason}."""
        self._need_admin()
        retry = path is not None if retry is None else retry
        src = LockedFile(path or self.path)
        if src.family != self.family:
            raise LockError("other_family")
        if not src.signature_ok() or src.manifest["admin_pub"] != self.m["admin_pub"]:
            raise LockError("tampered", "copy manifest")
        src_akeys = _unseal_json(self.mk, src.manifest["admin_keys"], _aad(self.family, "admin"))
        src_users = src.users()
        merged = self.akeys.setdefault("merged", [])
        done_ids = set(merged)
        refused = self.akeys.setdefault("refused", {})
        fidmaps = self.akeys.setdefault("fidmap", {})
        report = []
        lnames = {}
        for x in self.lf.manifest["layers"]:
            try:
                lnames[x["id"]] = _unseal_json(self.keys[x["id"]], x["meta"],
                                                     _aad(self.family, "meta", x["id"]))["name"]
            except (crypto.CryptoError, KeyError):
                pass
        rows = []  # of the change set in hand

        def add(user, layer, op, count, ok, reason=""):
            if count:
                rows.append({"user": user, "layer": layer, "op": op, "count": count, "ok": ok, "reason": reason})

        def settle(key, env, before, done, waiting, adds=()):
            why = sorted([r["op"], r["reason"], r["count"]] for r in rows if not r["ok"])
            if waiting:
                refused[key] = {"why": why, "done": done, "uid": env.get("uid"), "lid": env.get("lid"),
                                "adds": list(adds)}
            else:
                refused.pop(key, None)
            # anything applied counts as merged, so that an older Biruni never applies it a second time
            if (not waiting or any(done.values())) and key not in done_ids:
                merged.append(key)
                done_ids.add(key)
            # looked at again with the same answer: nothing new to say
            if not (before and why == before["why"] and not any(r["ok"] for r in rows)):
                report.extend(rows)
            rows.clear()

        now_users = self.users_now()
        for env, _ in src.change_sets():
            uid, lid = env.get("uid"), env.get("lid")
            key, old_password, signed = self._record_key(src, env, now_users, src_users)
            before = refused.get(key)
            if before is None and key in done_ids:
                continue
            if before is not None and not retry:
                continue
            uname = self.akeys["users"].get(uid, {}).get("name") or src_akeys["users"].get(uid, {}).get("name", "?")
            lname = lnames.get(lid, src_akeys["layers"].get(lid, {}).get("name", "?"))
            done = {k: list((before or {}).get("done", {}).get(k, [])) for k in ("adds", "edits", "deletes")}
            changes = self._open_changes(src_akeys, env) if signed else None
            if changes is None:
                add(uname, lname, "all", 1, False, "unreadable" if signed else "signature")
                settle(key, env, before, done, True)
                continue
            left = {}  # what of it is not applied yet
            for k in ("adds", "edits", "deletes"):
                had_done = set(done[k])
                left[k] = [it for it in changes.get(k, []) if (it if k == "deletes" else it["fid"]) not in had_done]
            new_fids = [it["fid"] for it in left["adds"]]
            if old_password and not retry:
                add(uname, lname, "all", 1, False, "old_password")
                settle(key, env, before, done, True, new_fids)
                continue
            cur = now_users.get(uid)
            if changes.get("schema"):
                add(uname, lname, "schema", 1, False, "schema")
            if cur is None or _expired(cur) or cur.get("disabled") or lid not in self.akeys["layers"]:
                for op, k in (("add", "adds"), ("edit", "edits"), ("delete", "deletes")):
                    add(uname, lname, op, len(left[k]), False,
                        "user_removed" if lid in self.akeys["layers"] else "no_layer")
                settle(key, env, before, done, any(left.values()), new_fids)
                continue
            now = norm_rights((cur.get("rights") or {}).get(lid))
            was = src_users.get(uid, {})
            # a first look: allowed when the copy was made and now. Looked at again by the administrator: now.
            had = now if before else norm_rights((was.get("rights") or {}).get(lid))
            eff = "".join(ch for ch in RIGHTS if ch in had and ch in now)
            by_id = {}
            for fname, v in list(src_akeys.get("fields", {}).get(lid, {}).items()) + \
                    list(self.akeys.get("fields", {}).get(lid, {}).items()):
                by_id[v["id"]] = fname
            hidden = {by_id.get(f) for f in (cur.get("hidden") or {}).get(lid, [])}
            if not before:
                hidden |= {by_id.get(f) for f in (was.get("hidden") or {}).get(lid, [])}
            hidden.discard(None)
            if "v" not in eff:
                for op, k in (("add", "adds"), ("edit", "edits"), ("delete", "deletes")):
                    add(uname, lname, op, len(left[k]), False, "no_view")
                settle(key, env, before, done, any(left.values()), new_fids)
                continue
            fmap = fidmaps.setdefault(f"{uid}|{lid}", {})
            # the user's numbers of new features still refused: nothing else may be changed in their place
            unborn = {str(f) for k, r in refused.items() if k != key and r.get("uid") == uid and r.get("lid") == lid
                      for f in r.get("adds", []) if str(f) not in fmap}
            unborn |= {str(f) for f in new_fids} if "a" not in eff else set()
            allowed = {"adds": [], "edits": [], "deletes": []}
            waiting = False
            for op, right, k in (("add", "a", "adds"), ("edit", "e", "edits"), ("delete", "d", "deletes")):
                items = left[k]
                if not items:
                    continue
                if right not in eff:
                    add(uname, lname, op, len(items), False, "no_" + op)
                    waiting = True
                    continue
                if k != "adds":
                    ready = [it for it in items if str(it if k == "deletes" else it["fid"]) not in unborn]
                    add(uname, lname, "missing", len(items) - len(ready), False, "missing")
                    waiting = waiting or len(ready) < len(items)
                    items = ready
                if k != "deletes":
                    ok_items = [it for it in items if not (set((it.get("attrs") or {})) & hidden)]
                    add(uname, lname, op, len(items) - len(ok_items), False, "hidden_field")
                    waiting = waiting or len(ok_items) < len(items)
                    items = ok_items
                allowed[k] = items
            if any(allowed.values()):
                ml = self.mounted.get(lid)
                if ml is None:
                    self.mount()
                    ml = self.mounted[lid]
                got = gpkg.apply(ml.path, ml.name, allowed, fmap, keep_fids=False)
                add(uname, lname, "add", got["adds"], True)
                add(uname, lname, "edit", got["edits"], True)
                add(uname, lname, "delete", got["deletes"], True)
                add(uname, lname, "missing", len(got["missing"]), False, "missing")
                for k in allowed:
                    done[k] += [it if k == "deletes" else it["fid"] for it in allowed[k]]
            added = set(done["adds"])
            settle(key, env, before, done, waiting, [f for f in new_fids if f not in added])
        self._collect_audit(src)
        ok = sum(r["count"] for r in report if r["ok"])
        bad = sum(r["count"] for r in report if not r["ok"])
        self.log("merge", {"file": os.path.basename(src.path), "applied": ok, "refused": bad,
                           "refusals": [r for r in report if not r["ok"]][:50]})
        self.model_dirty = True
        return report

    # ---- copies for users --------------------------------------------------------------------------------------
    def send_to(self, uids, out_path, only_visible=True):
        """A copy of the saved file for some users (and the administrator). only_visible=True leaves out the
        pieces none of them may see, so the copy does not even carry their ciphertext."""
        self._need_admin()
        if self.dirty():
            self._admin_save()
        lf = LockedFile(self.path)
        m = json.loads(lf.manifest_bytes.decode("utf-8"))
        keep = set(uids)
        users = [u for u in m["users"] if u.get("role") == "admin" or u["uid"] in keep]
        m["users"] = users
        chosen = [u for u in users if u.get("role") != "admin" and not u.get("disabled")]
        blobs = {}
        layers = []
        for x in m["layers"]:
            seen_by = [u for u in chosen if "v" in norm_rights((u.get("rights") or {}).get(x["id"]))]
            if only_visible and not seen_by:
                continue
            x = dict(x)
            if only_visible:
                x["fields"] = [fe for fe in x.get("fields", [])
                               if any(fe["id"] not in (u.get("hidden") or {}).get(x["id"], []) for u in seen_by)]
            blobs[x["blob"]] = lf.blob(x["blob"], x["hash"])
            for fe in x.get("fields", []):
                blobs[fe["blob"]] = lf.blob(fe["blob"], fe["hash"])
            layers.append(x)
        m["layers"] = layers
        m.pop("archive", None)
        m["copy_of"] = {"version": m["version"], "made": _now(), "partial": bool(only_visible)}
        self._write(out_path, m, blobs)
        names = [self.akeys["users"].get(u, {}).get("name", "?") for u in uids]
        self.log("send", {"to": names, "file": os.path.basename(out_path), "layers": len(layers),
                          "only_visible": bool(only_visible)})
        return out_path


# ---- creating a locked database ---------------------------------------------------------------------------------
def create(src, layer_names, out_path, admin_name, admin_password, recovery_code, progress=None):
    """Locks layers of a GeoPackage into out_path (*.bgpkg). The original file is not changed."""
    family = uuid.uuid4().hex
    mk = crypto.random_key()
    admin_seed = os.urandom(32)
    admin_pub = crypto.b64(crypto.public_key(admin_seed))
    box_priv, box_pub = crypto.box_keypair()
    admin_uid = _id("u")
    akeys = {"layers": {}, "fields": {}, "users": {admin_uid: {"name": admin_name.strip(), "uk": ""}},
             "merged": [], "fidmap": {}}
    info = {n: (g, c, f) for n, g, c, f in gpkg.list_layers(src)}
    blobs, layers = {}, []
    gpkg.hold_memory_temp()
    try:
        for i, name in enumerate(layer_names):
            if progress:
                progress(i, len(layer_names), name)
            lid = _id("l")
            key = crypto.random_key()
            data = gpkg.extract_layer(src, name)
            bid = "L" + lid
            blobs[bid] = crypto.seal(key, data, _aad(family, "blob", bid), compress=True)
            del data
            geom, count, fields = info.get(name, ("", 0, []))
            layers.append({"id": lid, "blob": bid, "hash": crypto.sha256(blobs[bid]), "fields": [],
                           "meta": crypto.seal_json(key, {"name": name, "geom": geom, "count": count, "fields": fields},
                                                    _aad(family, "meta", lid))})
            akeys["layers"][lid] = {"key": crypto.b64(key), "name": name, "protected": [], "viewers": [admin_uid]}
    finally:
        gpkg.release_memory_temp()
    admin_wrap = {"uid": admin_uid, "name": admin_name.strip(), "seed": crypto.b64(admin_seed), "mk": crypto.b64(mk),
                  "box_priv": crypto.b64(box_priv), "admin_pub": admin_pub}
    kdf = crypto.new_kdf()
    kek = crypto.derive(admin_password, kdf)
    admin_rec = {"uid": admin_uid, "lookup": lookup(family, admin_name), "role": "admin", "pub": admin_pub,
                 "kdf": kdf, "wrap": crypto.seal_json(kek, admin_wrap, _aad(family, "wrap", admin_uid)),
                 "grants": None, "rights": {}, "hidden": {}, "can": {"export": True, "print": True, "copy": True},
                 "expires": "", "disabled": False}
    rkey = crypto.recovery_key(recovery_code, family)
    archive = [{"t": int(time.time()), "uid": admin_uid, "user": admin_name.strip(), "action": "create",
                "details": {"layers": list(layer_names), "source": os.path.basename(src)}, "signed": True,
                "chain": True, "sig": "create"}]
    akey = crypto.hkdf(mk, family.encode("ascii"), b"biruni-locked-archive")
    blobs["AUDIT"] = crypto.seal(akey, crypto.canonical({"entries": archive}), _aad(family, "blob", "AUDIT"),
                                 compress=True)
    m = {"biruni_locked": 1, "kind": "database", "family": family, "version": 1, "created": _now(), "saved": _now(),
         "admin_pub": admin_pub, "box_pub": crypto.b64(box_pub), "users": [admin_rec],
         "recovery": {"wrap": crypto.seal_json(rkey, admin_wrap, _aad(family, "recovery"))},
         "admin_keys": crypto.seal_json(mk, akeys, _aad(family, "admin")), "layers": layers,
         "archive": {"blob": "AUDIT", "hash": crypto.sha256(blobs["AUDIT"])}}
    mb = crypto.canonical(m)
    sig = crypto.sign(admin_seed, SIG_PREFIX + mb)
    write_records(out_path, [(b"M", mb), (b"S", sig)] + [(b"B", blob_record(b, c)) for b, c in blobs.items()])
    return out_path
