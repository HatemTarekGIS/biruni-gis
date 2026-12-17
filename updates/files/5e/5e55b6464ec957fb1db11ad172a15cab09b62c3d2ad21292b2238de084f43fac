"""Which copy of Biruni runs: the one installed with the program, or a newer one an update put in the user's folder.

Read once, before anything else of Biruni is imported (``biruni/__init__.py``), so it uses nothing but the
standard library. The state of the updates is one small file, ``state.json``, in the updates folder:

    {"current": "0.2.3", "previous": "0.2.2", "next": "0.2.4", "trial": false, "bad": ["0.2.1"]}

* ``next`` - staged by an update and verified: it becomes current at this start, on trial.
* ``trial`` - a version on trial that did not say it started well (``healthy``) before Biruni was opened again
  is taken for broken: it goes to ``bad`` and the previous copy runs instead.
* A copy is used only when it is newer than the installed one: installing a newer Biruni wins over any update.
* A copy is used only when it proves itself at every start: the signed list it was built from sits inside it
  (``.biruni-manifest.json`` and its signatures), it must verify against the keys of the INSTALLED version.py (a copy
  cannot choose its own keys), every file it lists must be there with the listed size and SHA-256, and nothing else
  may be in it (compiled caches are deleted first: a planted .pyc would run instead of its source). A file in the
  user's folder that says "verified" is not enough: any program of the same user could write that.
"""
import hashlib
import json
import os
import re
import shutil
import sys
import time

STATE = "state.json"
MARK = ".biruni-update.json"     # in each staged copy: its version and that it was verified
MANIFEST = ".biruni-manifest.json"     # the signed list the copy was built from, kept inside it
MANIFEST_SIGS = ".biruni-manifest.sigs"     # {"sigs": [{"k": first 16 hex of the key, "s": hex}]} over SIG_PREFIX + list
MANIFEST_SIG = ".biruni-manifest.sig"       # the legacy signature (hex over the raw list), when the list had one
SIG_PREFIX = b"biruni-update-1\n"
FORMAT = "biruni-update"
MAX_MANIFEST = 4 * 1024 * 1024
KEEP_NAMES = ".biruni-"     # files of a copy that are not in its list
LAST_WHY = [""]      # why the last copy was not used (for the log and the tests)


def root():
    """The updates folder, or None when this is not an installed Biruni (tests and development use the code as
    it is). BIRUNI_UPDATES may point it elsewhere (tests)."""
    if os.environ.get("BIRUNI_UPDATES"):
        return os.environ["BIRUNI_UPDATES"]
    if not os.environ.get("BIRUNI_HOME") or os.environ.get("BIRUNI_NO_UPDATES"):
        return None
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.join(base, "Biruni GIS", "updates")


def parse_version(text):
    nums = [int(n) for n in re.findall(r"\d+", str(text or ""))[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def folder_version(plugin_dir):
    """The VERSION in a copy's version.py (read as text, nothing imported)."""
    try:
        with open(os.path.join(plugin_dir, "version.py"), encoding="utf-8") as f:
            m = re.search(r'^VERSION\s*=\s*["\']([^"\']+)["\']', f.read(), re.M)
        return m.group(1) if m else ""
    except OSError:
        return ""


def copy_dir(updates, version):
    return os.path.join(updates, version, "biruni")


def read_state(updates):
    try:
        with open(os.path.join(updates, STATE), encoding="utf-8") as f:
            s = json.load(f)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def write_state(updates, state):
    os.makedirs(updates, exist_ok=True)
    tmp = os.path.join(updates, STATE + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    os.replace(tmp, os.path.join(updates, STATE))


VERSION_RE = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\Z")


# ---- the keys this installation trusts --------------------------------------------------------------------------
def pins_from_text(text):
    """(keys, revoked) - lists of 64-hex public keys - written in a version.py (read as text: UPDATE_KEY, the quoted
    strings of UPDATE_KEYS, and those of UPDATE_KEYS_REVOKED; comment lines are ignored)."""
    body = "\n".join(ln for ln in str(text or "").splitlines() if not ln.lstrip().startswith("#"))
    hexkey = r'["\']([0-9a-fA-F]{64})["\']'
    keys, revoked = [], []
    m = re.search(r"^UPDATE_KEY\s*=\s*" + hexkey, body, re.M)
    if m:
        keys.append(m.group(1).lower())
    m = re.search(r"^UPDATE_KEYS\s*=\s*\((.*?)\)", body, re.M | re.S)
    if m:
        keys += [k.lower() for k in re.findall(hexkey, m.group(1)) if k.lower() not in keys]
    m = re.search(r"^UPDATE_KEYS_REVOKED\s*=\s*\((.*?)\)", body, re.M | re.S)
    if m:
        revoked = [k.lower() for k in re.findall(hexkey, m.group(1))]
    return keys, revoked


def installed_pins(installed_dir):
    """The keys of the INSTALLED copy (a staged copy never decides which keys check it): {"keys", "revoked"}; the
    revoked ones are already taken out of "keys"."""
    try:
        with open(os.path.join(installed_dir, "version.py"), encoding="utf-8") as f:
            keys, revoked = pins_from_text(f.read())
    except OSError:
        keys, revoked = [], []
    return {"keys": [k for k in keys if k not in revoked], "revoked": revoked}


_ED = []


def _ed25519(vendor_dir=None):
    """The Ed25519 of the bundled 'cryptography' library (found beside the program when it is not on the path yet),
    or None. Imported on the first need only."""
    if _ED:
        return _ED[0]
    mod = None
    for attempt in (1, 2):
        try:
            from cryptography.hazmat.primitives.asymmetric import ed25519 as mod
            break
        except ImportError:
            if attempt == 1 and vendor_dir and os.path.isdir(vendor_dir) and vendor_dir not in sys.path:
                sys.path.append(vendor_dir)
            else:
                break
    if mod is not None:     # a failed import is tried again later (the vendor folder may be on the path by then)
        _ED.append(mod)
    return mod


def verify_sig(public_hex, sig_hex, message, vendor_dir=None):
    ed = _ed25519(vendor_dir)
    if ed is None:
        return False
    try:
        ed.Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex)).verify(bytes.fromhex(str(sig_hex).strip()),
                                                                                  message)
        return True
    except Exception:  # noqa: BLE001 - any failure is "not valid"
        return False


def verify_manifest(data, sigs_text, legacy_sig, keys, revoked=(), vendor_dir=None):
    """How the signed list ``data`` (raw bytes) is vouched for, or None.
    * "sigs": one entry of ``sigs_text`` ({"sigs": [{"k": first 16+ hex of a key, "s": hex}]}) verifies over
      SIG_PREFIX + data with a key of ``keys`` that is not revoked;
    * "legacy": ``legacy_sig`` (hex) verifies over the raw bytes with such a key (the signature file of the first
      versions of the updater: what the list that is live today carries)."""
    allowed = [k.lower() for k in keys if k.lower() not in {r.lower() for r in revoked}]
    if sigs_text:
        try:
            entries = json.loads(sigs_text if isinstance(sigs_text, str) else bytes(sigs_text).decode("utf-8"))["sigs"]
        except (ValueError, KeyError, TypeError, UnicodeDecodeError):
            entries = []
        for e in (entries if isinstance(entries, list) else [])[:8]:
            if not isinstance(e, dict):
                continue
            k, sig = str(e.get("k") or "").lower(), str(e.get("s") or "")
            if len(k) < 16:
                continue
            for pub in allowed:
                if pub.startswith(k) and verify_sig(pub, sig, SIG_PREFIX + data, vendor_dir):
                    return "sigs"
    if legacy_sig:
        for pub in allowed:
            if verify_sig(pub, legacy_sig, data, vendor_dir):
                return "legacy"
    return None


# ---- a staged copy proves itself ------------------------------------------------------------------------------------
def _read(path, limit):
    with open(path, "rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise OSError("too large")
    return data


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def purge_pycache(folder):
    """Deletes every compiled cache below ``folder``: Python would run a planted .pyc instead of the source."""
    for d, dirs, _names in os.walk(folder):
        for x in [x for x in dirs if x == "__pycache__"]:
            shutil.rmtree(os.path.join(d, x), ignore_errors=True)
            dirs.remove(x)


def _is_link(path):
    return os.path.islink(path) or getattr(os.path, "isjunction", lambda p: False)(path)


def verify_copy(d, version, pins, vendor_dir=None):
    """"" when the staged copy in ``d`` proves itself, else the reason (English, for the log): the signed list inside it
    verifies with a key of ``pins``, says this version, and the copy holds exactly the files it lists with their size
    and SHA-256 (plus the ``.biruni-*`` files at the top)."""
    try:
        data = _read(os.path.join(d, MANIFEST), MAX_MANIFEST)
    except OSError:
        return "the copy has no signed list inside it"
    sigs = legacy = ""
    try:
        sigs = _read(os.path.join(d, MANIFEST_SIGS), 65536).decode("utf-8", "replace")
    except OSError:
        pass
    try:
        legacy = _read(os.path.join(d, MANIFEST_SIG), 4096).decode("ascii", "replace").strip()
    except OSError:
        pass
    if not verify_manifest(data, sigs, legacy, pins.get("keys") or [], pins.get("revoked") or [], vendor_dir):
        return "the signed list inside the copy is not signed by a key this installation trusts"
    try:
        m = json.loads(data.decode("utf-8"))
    except ValueError:
        return "the signed list inside the copy cannot be read"
    listed = m.get("files") if isinstance(m, dict) else None
    if m.get("format") != FORMAT or m.get("version") != version or not isinstance(listed, dict):
        return "the signed list inside the copy is not the list of this version"
    purge_pycache(d)
    seen, todo = set(), []
    for dirpath, dirs, names in os.walk(d):
        for x in dirs:
            if _is_link(os.path.join(dirpath, x)):
                return "a link inside the copy"
        for n in names:
            p = os.path.join(dirpath, n)
            if dirpath == d and n.startswith(KEEP_NAMES):
                continue
            rel = os.path.relpath(p, d).replace(os.sep, "/")
            ent = listed.get(rel)
            if not (isinstance(ent, (list, tuple)) and len(ent) == 2):
                return "a file that is not in the signed list: " + rel
            if _is_link(p) or os.path.getsize(p) != ent[1]:
                return "a file that differs from the signed list: " + rel
            seen.add(rel)
            todo.append((rel, p, ent[0]))
    missing = [r for r in listed if r not in seen]
    if missing:
        return "a file of the signed list is missing: " + missing[0]

    def same(item):
        try:
            return _sha256_file(item[1]) == item[2]
        except OSError:
            return False

    # hashing waits on the disk (and on virus scanners opening each file) more than it computes: a few threads at once
    # make the check about three times faster on a cold disk, and hashlib lets go of the interpreter while it hashes
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=4) as pool:
        for item, ok in zip(todo, pool.map(same, todo)):
            if not ok:
                return "a file that differs from the signed list: " + item[0]
    return ""


def usable(updates, version, pins=None, vendor_dir=None):
    """True when the staged copy of ``version`` may run: it carries the verified mark AND it proves itself against the
    keys in ``pins`` (``installed_pins``; without them nothing is trusted)."""
    LAST_WHY[0] = ""
    if not version or not VERSION_RE.match(str(version)):
        LAST_WHY[0] = "not a version"
        return False
    d = copy_dir(updates, version)
    if not os.path.isfile(os.path.join(d, "__init__.py")):
        LAST_WHY[0] = "no such copy"
        return False
    try:
        with open(os.path.join(d, MARK), encoding="utf-8") as f:
            mark = json.load(f)
    except (OSError, ValueError):
        LAST_WHY[0] = "no mark"
        return False
    if not (mark.get("version") == version and mark.get("verified") is True and folder_version(d) == version):
        LAST_WHY[0] = "the mark does not match"
        return False
    why = verify_copy(d, version, pins or {}, vendor_dir)
    if why:
        LAST_WHY[0] = why
        return False
    return True


def pick(installed_dir):
    """The folder of the copy to run (a staged update), or None for the installed one."""
    updates = root()
    if not updates or not os.path.isdir(updates):
        return None
    state = read_state(updates)
    bad = list(state.get("bad") or [])
    changed = False
    pins = installed_pins(installed_dir)
    vendor = os.path.normpath(os.path.join(installed_dir, "..", "..", "python"))

    proved = {}

    def good(version):
        """usable(), once per version in this start; a copy that is there but fails its proof goes to ``bad`` (the
        installed copy runs)."""
        if version not in proved:
            ok = proved[version] = usable(updates, version, pins, vendor)
            if not ok and LAST_WHY[0] not in ("", "no such copy", "not a version") and version not in bad:
                bad.append(version)
        return proved[version]

    if state.get("trial") and state.get("current"):
        # the version on trial never said it started well: back to the one before
        bad.append(state["current"])
        state.update(current=state.get("previous"), previous=None, trial=False, bad=bad[-20:])
        changed = True
    nxt = state.get("next")
    if nxt:
        if nxt not in bad and good(nxt):
            if state.get("current") != nxt:
                state["previous"] = state.get("current")
            state.update(current=nxt, trial=True, trial_since=time.time())
        state["next"] = None
        changed = True
    cur = state.get("current")
    installed = parse_version(folder_version(installed_dir))
    # a full install of the same or a newer version than the staged copies: they will never run again (an unparsable
    # version counts as 0.0.0), so they are let go and ``healthy`` removes their folders. This runs from the installed
    # copy, so it works from the first installer that carries it
    if cur and parse_version(cur) <= installed:
        state.update(current=None, trial=False)
        cur = None
        changed = True
    if state.get("previous") and parse_version(state["previous"]) <= installed:
        state["previous"] = None
        changed = True
    chosen = None
    if cur and cur not in bad and parse_version(cur) > installed and good(cur):
        chosen = copy_dir(updates, cur)
    elif state.get("trial"):
        state["trial"] = False   # nothing to try: the installed copy runs
        changed = True
    if bad != list(state.get("bad") or []):
        state["bad"] = bad[-20:]
        if cur and cur in bad and chosen is None:
            state.update(current=None, previous=None, trial=False)      # the installed copy runs
        changed = True
    if changed:
        try:
            write_state(updates, state)
        except OSError:
            pass
    return chosen


def healthy():
    """Biruni started well with the copy it runs: the trial is over, and copies other than this one and the one
    before are removed."""
    updates = root()
    if not updates or not os.path.isdir(updates):
        return
    state = read_state(updates)
    if state.get("trial"):
        state["trial"] = False
        write_state(updates, state)
    keep = {state.get("current"), state.get("previous"), state.get("next")}
    for name in os.listdir(updates):
        p = os.path.join(updates, name)
        if os.path.isdir(p) and name not in keep and not name.startswith("_"):
            shutil.rmtree(p, ignore_errors=True)
