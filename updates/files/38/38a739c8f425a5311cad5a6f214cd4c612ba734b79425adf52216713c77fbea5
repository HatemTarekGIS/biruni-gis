"""Updates of Biruni's own code without downloading the whole program.

The publisher (scripts/publish_update.py) puts on the web a list of every file of this folder with its SHA-256,
signed with a key only the publisher holds (Ed25519), and each file once, named by its SHA-256. Here:

  1. ``check`` reads the list and refuses it unless a signature of a trusted key is right, the list is not older than
     one seen before (``seq``) and the version is newer. ``beacon`` tells the site, in a request of its own, that
     this version is in use (the counting the installer's privacy page describes).
  2. ``stage`` builds the new copy in the user's folder: a file this computer already has (same SHA-256) is
     copied from the copy that runs; only the others are downloaded, several at a time, each checked against its
     SHA-256. What arrived is kept (``_parts``), so a download that was cut goes on from there the next time.
  3. The copy gets the signed list inside it and is marked verified and set as ``next``: it runs from the next start
     only if it proves itself again against that list (update/boot.py).

Nothing here changes the running program, and nothing reaches the program's own folder.
"""
import datetime as dt
import hashlib
import http.client
import json
import os
import queue
import random
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import boot

FORMAT = boot.FORMAT
SKIP = ("__pycache__",)
VERSION_RE = boot.VERSION_RE
MAX_SIGS = 64 * 1024            # the signature files are tiny
MAX_FILE = 256 * 1024 * 1024    # one file of a copy
MAX_TOTAL = 2 * 1024 ** 3       # all files of a copy
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
AT_ONCE = 8                     # files asked for at the same time
TRIES = 4                       # for one file; the waits between them grow (PAUSE, then three times that, ...)
PAUSE = 1.0
PARTS = "_parts"                # in the updates folder: files that arrived, by their SHA-256, until the copy is built


class UpdateError(Exception):
    pass


def fetch(url, timeout=30, limit=None):
    """The bytes at ``url``; with ``limit``, more than that many bytes is an UpdateError (a hostile server cannot make
    this program read for ever)."""
    req = urllib.request.Request(url, headers={"User-Agent": "BiruniGIS-update", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if limit is None:
            return r.read()
        data = r.read(limit + 1)
    if len(data) > limit:
        raise UpdateError("an answer larger than it should be")
    return data


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def files_of(folder):
    """{relative path with /: absolute path} of a copy of the plugin (compiled caches and the ``.biruni-*`` files an
    update puts in a copy left out)."""
    out = {}
    for d, dirs, names in os.walk(folder):
        dirs[:] = [x for x in dirs if x not in SKIP]
        for n in names:
            if n.endswith((".pyc", ".pyo")) or n.startswith(boot.KEEP_NAMES):
                continue
            p = os.path.join(d, n)
            out[os.path.relpath(p, folder).replace(os.sep, "/")] = p
    return out


def _need_ed25519():
    """Make the signature library usable before any list is judged. The engine itself does not have it: it is in
    Biruni's own python folder, which is put on the path on first need only. Without this, the first check after a
    start found no library and called a good list "not signed" (0.3.15 and 0.3.16). A missing library is an error of
    its own, never "not signed"."""
    from .. import vendor

    vendor.ensure_vendor()
    if boot._ed25519(vendor.VENDOR) is None:
        raise UpdateError("the signature library could not be loaded, so the update list was not checked")


def verify(manifest_bytes, sig_hex, public_hex):
    from ..secure import crypto

    try:
        return crypto.verify(bytes.fromhex(public_hex), bytes.fromhex(sig_hex.strip()), manifest_bytes)
    except (ValueError, TypeError):
        return False


def count_query(running_version, engine_version, kind):
    """The query of the first check of a UTC day (``kind`` "d") or of a UTC day that is also the first of its month
    ("dm"): ``?v=0.3.0&e=4.2&n=dm``. Only the two version numbers and that mark; no install number, nothing else
    (privacy.html#counting). "" for any other ``kind``."""
    if kind not in ("d", "dm"):
        return ""
    q = {"v": ".".join(str(n) for n in boot.parse_version(running_version))}
    m = re.match(r"\d{1,2}\.\d{1,2}", str(engine_version or ""))
    if m:
        q["e"] = m.group(0)
    q["n"] = kind
    return "?" + urllib.parse.urlencode(q)


def beacon_url(base_url, running_version, engine_version, kind):
    """https://<site>/api/check?v=..&e=..&n=d|dm - the site's own counting address, beside the update folder. "" when
    ``kind`` is not a counted one."""
    q = count_query(running_version, engine_version, kind)
    if not q:
        return ""
    p = urllib.parse.urlsplit(base_url)
    return urllib.parse.urlunsplit((p.scheme, p.netloc, "/api/check", "", "")) + q


def live_blocked(url):
    """True when BIRUNI_NO_LIVE=1 or BIRUNI_NO_UPDATES is set and ``url`` does not point at loopback."""
    if os.environ.get("BIRUNI_NO_LIVE") != "1" and not os.environ.get("BIRUNI_NO_UPDATES"):
        return False
    host = (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()
    return host not in ("127.0.0.1", "localhost")


def beacon(base_url, running_version, engine_version, kind, timeout=5):
    """Tells the site, once the list was read well, that this version is in use (the first check of a UTC day / month,
    ``kind`` "d" / "dm"). A separate request - the list and its files are never asked for with a query. Nothing waits
    for it and any error is ignored."""
    url = beacon_url(base_url, running_version, engine_version, kind)
    if not url or live_blocked(url):
        return None

    def run():
        try:
            fetch(url, timeout=timeout, limit=1024)
        except Exception:  # noqa: BLE001 - counting is never worth an error
            pass

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def _keys_of(public):
    return [public.lower()] if isinstance(public, str) else [str(k).lower() for k in public or ()]


def _default_revoked():
    try:
        from .. import version

        return [str(k).lower() for k in getattr(version, "UPDATE_KEYS_REVOKED", ())]
    except Exception:  # noqa: BLE001
        return []


def _note_seq(seq, legacy):
    """Remembers the highest sequence number of a list seen (state.json); a lower one later is a replay of an old list.
    UpdateError when this list is older than one already seen."""
    updates = boot.root()
    if not updates:
        return
    state = boot.read_state(updates)
    last = state.get("seq")
    last = last if isinstance(last, int) and not isinstance(last, bool) else None
    if legacy:
        if last is not None:
            raise UpdateError("an update list without a sequence number, after ones that had it")
        return
    if last is not None and seq < last:
        raise UpdateError("an update list older than one already seen")
    if last is None or seq > last:
        state["seq"] = seq
        try:
            boot.write_state(updates, state)
        except OSError:
            pass


def check(base_url, public_hex, running_version, engine_version=None, revoked=None, now=None, name="manifest"):
    """The signed list of the newest version when it is newer than ``running_version`` and fits this engine,
    else None. UpdateError when the list cannot be trusted.

    ``public_hex``: the public key (hex) or the keys (a list) that may sign the list; ``revoked`` (default:
    version.UPDATE_KEYS_REVOKED) are never accepted. The list carries signatures in ``manifest.sigs`` (each over
    ``biruni-update-1\\n`` + the list; any trusted key will do) and, as the first versions of Biruni's updater read
    it, ``manifest.sig`` (the first key over the raw list). ``manifest.sigs`` is tried first and, when it is not there
    (404) or does not verify, ``manifest.sig`` is. A list without ``seq`` is the old kind: it is accepted through
    ``manifest.sig`` only, and not after lists with ``seq`` were seen. A list with ``seq`` is refused when ``seq`` is
    lower than the highest seen (state.json). Past its ``expires`` the list still installs a newer version, flagged
    ``stale``.

    ``name``: the list's file name without its ending (version.UPDATE_LIST).

    The returned list also carries ``_signed`` (the raw bytes and the signatures that verified) for ``stage``."""
    _need_ed25519()
    keys, revoked = _keys_of(public_hex), [str(k).lower() for k in (_default_revoked() if revoked is None else revoked)]
    base = base_url.rstrip("/") + "/"
    data = fetch(base + name + ".json", limit=boot.MAX_MANIFEST)
    sigs_text, legacy_text, legacy_ok, via = "", "", False, None
    try:
        sigs_text = fetch(base + name + ".sigs", limit=MAX_SIGS).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    if sigs_text:
        via = boot.verify_manifest(data, sigs_text, "", keys, revoked)
        if via is None:
            sigs_text = ""

    asked_legacy = []

    def legacy():
        nonlocal legacy_text, legacy_ok
        if not asked_legacy:
            asked_legacy.append(True)
            try:
                legacy_text = fetch(base + name + ".sig", limit=MAX_SIGS).decode("ascii", "replace").strip()
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
            legacy_ok = bool(legacy_text) and boot.verify_manifest(data, "", legacy_text, keys, revoked) == "legacy"
        return legacy_ok

    if via is None:
        if not legacy():
            raise UpdateError("the update list is not signed by Biruni's key")
        via = "legacy"
    try:
        m = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise UpdateError("not an update list") from e
    if not isinstance(m, dict) or m.get("format") != FORMAT or not isinstance(m.get("files"), dict):
        raise UpdateError("not an update list")
    if not VERSION_RE.match(str(m.get("version"))):
        raise UpdateError("not a version number")
    seq = m.get("seq")
    if seq is None:
        if via != "legacy" and not legacy():       # the amendment: a list without seq must carry the old signature
            raise UpdateError("the update list is not signed by Biruni's key")
        _note_seq(0, True)
        m["legacy"] = True
    else:
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0:
            raise UpdateError("the update list has a wrong sequence number")
        _note_seq(seq, False)
    exp = m.get("expires")
    if isinstance(exp, (int, float)) and not isinstance(exp, bool) and (now if now is not None else time.time()) > exp:
        m["stale"] = True
    m["_signed"] = {"manifest": data, "sigs": sigs_text if via == "sigs" else "", "sig": legacy_text if legacy_ok else ""}
    if boot.parse_version(m.get("version")) <= boot.parse_version(running_version):
        return None
    need = m.get("engine")
    if need and engine_version and boot.parse_version(engine_version) < boot.parse_version(need):
        m["installer"] = True    # this version needs a newer engine: the whole program, not an update
    return m


def valid_rel(rel):
    """A file name of an update list that may be written below the new copy: forward slashes only, no drive, no empty or
    dot-leading part (that also takes out ``..``, and the ``.biruni-*`` files of the copy itself), no Windows
    reserved name, no character Windows refuses."""
    if not isinstance(rel, str) or not rel or len(rel) > 240:
        return False
    if "\\" in rel or ":" in rel or rel.startswith("/") or any(ord(c) < 32 or c in '<>"|?*' for c in rel):
        return False
    for seg in rel.split("/"):
        if not seg or seg.startswith(".") or seg != seg.rstrip(" ."):
            return False
        if seg.split(".")[0].strip().upper() in WINDOWS_RESERVED:
            return False
    return True


def _target(dest, rel):
    """The path of ``rel`` below ``dest``; UpdateError when it would leave it."""
    p = os.path.abspath(os.path.join(dest, *rel.split("/")))
    base = os.path.abspath(dest)
    try:
        inside = os.path.commonpath([base, p]) == base and p != base
    except ValueError:      # another drive
        inside = False
    if not inside:
        raise UpdateError(f"a bad file name in the update list: {rel}")
    return p


def plan(manifest, running_dir):
    """What an update needs: (files to copy from the running copy, files to download)."""
    if not VERSION_RE.match(str(manifest.get("version"))):
        raise UpdateError("not a version number")
    have = files_of(running_dir)
    copy, get, total = {}, {}, 0
    for rel, ent in manifest["files"].items():
        if not valid_rel(rel):
            raise UpdateError(f"a bad file name in the update list: {rel}")
        if not (isinstance(ent, (list, tuple)) and len(ent) == 2 and isinstance(ent[0], str) and SHA_RE.match(ent[0])
                and isinstance(ent[1], int) and not isinstance(ent[1], bool) and 0 <= ent[1] <= MAX_FILE):
            raise UpdateError(f"a bad entry in the update list: {rel}")
        sha, size = ent
        total += size
        if total > MAX_TOTAL:
            raise UpdateError("the update list is larger than it should be")
        p = have.get(rel)
        if p is not None and os.path.getsize(p) == size and sha256_file(p) == sha:
            copy[rel] = p
        else:
            get[rel] = (sha, size)
    return copy, get


def _right(path, sha, size):
    try:
        return os.path.getsize(path) == size and sha256_file(path) == sha
    except OSError:
        return False


def _get_one(url, sha, size, path, stopped):
    """Put the file at ``url`` at ``path``, whole and right. A line that drops, a busy server and a cut answer are tried
    again a few times; the last error is raised."""
    for n in range(TRIES):
        try:
            data = fetch(url, timeout=60, limit=size)
            if len(data) == size and hashlib.sha256(data).hexdigest() == sha:
                tmp = f"{path}.{os.getpid()}-{threading.get_ident()}"
                with open(tmp, "wb") as f:
                    f.write(data)
                try:
                    os.replace(tmp, path)
                except OSError:                # another window of Biruni put the same file there just now
                    os.remove(tmp)
                    if not _right(path, sha, size):
                        raise
                return size
            err = UpdateError("did not arrive whole")
        except urllib.error.HTTPError as e:
            if e.code not in (408, 425, 429) and e.code < 500:
                raise
            err = e
        except http.client.HTTPException as e:
            err = OSError(str(e) or type(e).__name__)
        except (UpdateError, OSError) as e:
            err = e
        if n + 1 == TRIES or stopped.wait(PAUSE * 3 ** n * (1 + random.random() / 2)):
            raise err


def _download(get, base, parts, progress=None, cancelled=lambda: False):
    """Every file of ``get`` ({rel: (sha, size)}) into ``parts`` under its SHA-256. -> (files, bytes) that were downloaded.
    What arrived stays there when one fails. The threads are daemons: closing Biruni never waits for them."""
    need = {}
    for rel, (sha, size) in get.items():
        need.setdefault(sha, (size, rel))
    os.makedirs(parts, exist_ok=True)
    for n in os.listdir(parts):                # files of an older list, and halves of a write that was cut
        if n not in need:
            try:
                os.remove(os.path.join(parts, n))
            except OSError:
                pass
    todo, came, stopped = queue.SimpleQueue(), queue.SimpleQueue(), threading.Event()
    for item in need.items():
        todo.put(item)

    def work():
        while not stopped.is_set():
            try:
                sha, (size, rel) = todo.get_nowait()
            except queue.Empty:
                return
            path = os.path.join(parts, sha)
            try:
                came.put((rel, 0 if _right(path, sha, size) else _get_one(f"{base}files/{sha[:2]}/{sha}", sha, size, path, stopped), None))
            except BaseException as e:  # noqa: BLE001 - told to the caller
                came.put((rel, 0, e))

    for _ in range(min(AT_ONCE, len(need))):
        threading.Thread(target=work, daemon=True).start()
    files = total = 0
    try:
        for i in range(1, len(need) + 1):
            while True:
                if cancelled():
                    raise UpdateError("cancelled")
                try:
                    rel, size, err = came.get(timeout=0.5)
                    break
                except queue.Empty:
                    continue
            if isinstance(err, UpdateError):
                raise UpdateError(f"{rel} did not arrive whole") from None
            if err is not None:
                raise err
            files, total = files + bool(size), total + size
            if progress:
                progress(i, len(need))
    finally:
        stopped.set()
    return files, total


def _old_leftovers(updates, keep):
    """Half-built copies that earlier downloads left when Biruni was closed."""
    for n in os.listdir(updates):
        p = os.path.join(updates, n)
        try:
            if n.startswith("_staging-") and n != keep and time.time() - os.path.getmtime(p) > 86400:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def stage(manifest, base_url, running_dir, updates=None, progress=None, cancelled=lambda: False):
    """Build the new copy and set it to run from the next start. The signed list (and its signatures) is kept inside
    the copy: update/boot.py proves the copy against it at every start.
    -> {"version", "downloaded", "bytes", "copied"}"""
    updates = updates or boot.root()
    if not updates:
        raise UpdateError("not an installed Biruni")
    signed = manifest.get("_signed")
    if not signed or not (signed.get("sigs") or signed.get("sig")):
        raise UpdateError("the update list was not checked here")
    version = manifest["version"]
    if not VERSION_RE.match(str(version)):
        raise UpdateError("not a version number")
    final = os.path.join(updates, version)
    tmp = os.path.join(updates, f"_staging-{version}")
    if os.path.isdir(updates):
        _old_leftovers(updates, os.path.basename(tmp))
    if _whole(updates, version, running_dir, signed["manifest"]):
        _set_next(updates, version)     # already there, and perhaps another window runs from it: not built again
        return {"version": version, "downloaded": 0, "bytes": 0, "copied": 0}
    copy, get = plan(manifest, running_dir)
    parts = os.path.join(updates, PARTS)
    done, total = _download(get, base_url.rstrip("/") + "/", parts, progress, cancelled)
    shutil.rmtree(tmp, ignore_errors=True)
    dest = os.path.join(tmp, "biruni")
    os.makedirs(dest)
    try:
        for rel, src in copy.items():
            p = _target(dest, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            shutil.copy2(src, p)
        for rel, (sha, _size) in get.items():
            p = _target(dest, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            shutil.copyfile(os.path.join(parts, sha), p)
        if boot.folder_version(dest) != version:
            raise UpdateError("the copy does not say the version of the list")
        with open(os.path.join(dest, boot.MANIFEST), "wb") as f:
            f.write(signed["manifest"])
        if signed.get("sigs"):
            with open(os.path.join(dest, boot.MANIFEST_SIGS), "w", encoding="utf-8", newline="") as f:
                f.write(signed["sigs"])
        if signed.get("sig"):
            with open(os.path.join(dest, boot.MANIFEST_SIG), "w", encoding="ascii", newline="") as f:
                f.write(signed["sig"])
        with open(os.path.join(dest, boot.MARK), "w", encoding="utf-8") as f:
            json.dump({"version": version, "verified": True, "files": len(manifest["files"]),
                       "staged": dt.datetime.now().isoformat(timespec="seconds")}, f)
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    _set_next(updates, version)
    shutil.rmtree(parts, ignore_errors=True)
    return {"version": version, "downloaded": done, "bytes": total, "copied": len(copy)}


def _set_next(updates, version):
    state = boot.read_state(updates)
    state["next"] = version
    state["bad"] = [v for v in state.get("bad") or [] if v != version]   # published again: try it again
    boot.write_state(updates, state)


def _whole(updates, version, running_dir, signed_list):
    """True when the copy of this very list is already there and proves itself, as boot.py will ask at its start."""
    try:
        with open(os.path.join(boot.copy_dir(updates, version), boot.MANIFEST), "rb") as f:
            same = f.read() == signed_list
    except OSError:
        return False
    return same and boot.usable(updates, version, boot.installed_pins(running_dir))


def staged_version():
    updates = boot.root()
    return (boot.read_state(updates).get("next") if updates else None) or None


def is_bad(version):
    updates = boot.root()
    return bool(updates) and version in (boot.read_state(updates).get("bad") or [])
