"""Which copy of Biruni runs: the one installed with the program, or a newer one an update put in the user's folder.

Read once, before anything else of Biruni is imported (``biruni/__init__.py``), so it uses nothing but the
standard library. The state of the updates is one small file, ``state.json``, in the updates folder:

    {"current": "0.2.3", "previous": "0.2.2", "next": "0.2.4", "trial": false, "bad": ["0.2.1"]}

* ``next`` - staged by an update and verified: it becomes current at this start, on trial.
* ``trial`` - set by ``pick`` for a version's first start. The ``pick`` of an installed Biruni (which an update can never
  change) takes a start that still finds it set for a failure, so the copy clears it as its first step (``begin``) and
  judges itself: ``probation`` in the state and one file in ``_running`` per start that is not ready yet. LIMIT starts
  that died before the ready point (``healthy``) send it to ``bad``; a second window or a clean exit (``ended``) do not.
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
    tmp = os.path.join(updates, f"{STATE}.{os.getpid()}.tmp")     # two windows may write at once
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
    for attempt in range(10):
        try:
            os.replace(tmp, os.path.join(updates, STATE))
            return
        except PermissionError:      # another window is reading it this moment
            if attempt == 9:
                os.remove(tmp)
                raise
            time.sleep(0.05)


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


BUSY = "could not be read just now: "       # the start of a reason that says nothing about the copy itself


def _busy(e):
    """An error that passes by itself (a virus scanner holds the file, a disk that wakes up), not a missing file."""
    return isinstance(e, OSError) and not isinstance(e, (FileNotFoundError, NotADirectoryError)) and e.errno is not None


def verify_copy(d, version, pins, vendor_dir=None):
    """"" when the staged copy in ``d`` proves itself, else the reason (English, for the log): the signed list inside it
    verifies with a key of ``pins``, says this version, and the copy holds exactly the files it lists with their size
    and SHA-256 (plus the ``.biruni-*`` files at the top)."""
    try:
        data = _read(os.path.join(d, MANIFEST), MAX_MANIFEST)
    except OSError as e:
        return BUSY + MANIFEST if _busy(e) else "the copy has no signed list inside it"
    sigs = legacy = busy = ""
    try:
        sigs = _read(os.path.join(d, MANIFEST_SIGS), 65536).decode("utf-8", "replace")
    except OSError as e:
        busy = BUSY + MANIFEST_SIGS if _busy(e) else ""
    try:
        legacy = _read(os.path.join(d, MANIFEST_SIG), 4096).decode("ascii", "replace").strip()
    except OSError as e:
        busy = busy or (BUSY + MANIFEST_SIG if _busy(e) else "")
    if busy:
        return busy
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
            try:
                size = os.path.getsize(p)
            except OSError as e:
                return BUSY + rel if _busy(e) else "a file of the signed list is missing: " + rel
            if _is_link(p) or size != ent[1]:
                return "a file that differs from the signed list: " + rel
            seen.add(rel)
            todo.append((rel, p, ent[0]))
    missing = [r for r in listed if r not in seen]
    if missing:
        return "a file of the signed list is missing: " + missing[0]

    def same(item):
        try:
            return _sha256_file(item[1]) == item[2]
        except OSError as e:
            return None if _busy(e) else False

    # hashing waits on the disk (and on virus scanners opening each file) more than it computes: a few threads at once
    # make the check about three times faster on a cold disk, and hashlib lets go of the interpreter while it hashes
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=4) as pool:
        answers = list(zip(todo, pool.map(same, todo)))
    for item, ok in answers:
        if ok is False:
            return "a file that differs from the signed list: " + item[0]
    return next((BUSY + item[0] for item, ok in answers if ok is None), "")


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
        with open(os.path.join(d, "version.py"), "rb"):      # read below by folder_version, which cannot say "held"
            pass
        with open(os.path.join(d, MARK), encoding="utf-8") as f:
            mark = json.load(f)
    except (OSError, ValueError) as e:
        LAST_WHY[0] = BUSY + MARK if _busy(e) else "no mark"
        return False
    if not (mark.get("version") == version and mark.get("verified") is True and folder_version(d) == version):
        LAST_WHY[0] = "the mark does not match"
        return False
    why = verify_copy(d, version, pins or {}, vendor_dir)
    if why:
        LAST_WHY[0] = why
        return False
    return True


STARTING = 60             # seconds in which another window may still be on its way to begin()
BUSY_WAITS = (0.3, 1.0)   # a file that is held is asked for again after this many seconds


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

    proved, held = {}, set()

    def good(version):
        """usable(), once per version in this start; a copy that is there but fails its proof goes to ``bad`` (the
        installed copy runs). A copy with a file that something else holds is asked again, and stays for the next
        start: that is no fault of the copy."""
        if version not in proved:
            ok = usable(updates, version, pins, vendor)
            for wait in BUSY_WAITS:
                if ok or not LAST_WHY[0].startswith(BUSY):
                    break
                time.sleep(wait)
                ok = usable(updates, version, pins, vendor)
            proved[version] = ok
            if not ok and LAST_WHY[0].startswith(BUSY):
                held.add(version)
            elif not ok and LAST_WHY[0] not in ("", "no such copy", "not a version") and version not in bad:
                bad.append(version)
        return proved[version]

    try:
        since = time.time() - float(state.get("trial_since") or 0)
    except (TypeError, ValueError):
        since = STARTING
    if state.get("trial") and state.get("current") and not 0 <= since < STARTING:
        # the version on trial never said it started well: back to the one before. Not in its first minute: a second
        # window opened together with the first finds the mark of a start that is still going on
        bad.append(state["current"])
        state.update(current=state.get("previous"), previous=None, trial=False, bad=bad[-20:])
        changed = True
    nxt = state.get("next")
    if nxt:
        if nxt not in bad and good(nxt):
            if state.get("current") != nxt:
                state["previous"] = state.get("current")
            state.update(current=nxt, trial=True, trial_since=time.time())
        if nxt not in held:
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
    elif state.get("trial") and cur not in held:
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


# ---- the trial, judged by the copy itself ----------------------------------------------------------------------------
RUNNING = "_running"      # starts that have not reached the ready point; "_" also keeps older healthy() away from it
LIMIT = 2                 # this many failed starts, not one: a killed process or a power cut proves nothing
_start = {"file": None, "path": None}


def running_version(updates):
    """The version of the staged copy this code runs from, or None (the installed copy, tests)."""
    folder = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    version = os.path.basename(os.path.dirname(folder))
    try:
        if VERSION_RE.match(version) and os.path.samefile(folder, copy_dir(updates, version)):
            return version
    except OSError:
        pass
    return None


def _probation(state, version):
    p = state.get("probation")
    return p if isinstance(p, dict) and p.get("version") == version else None


def _sweep(updates, version):
    """Removes the files of ``version``'s starts that are over: a live start holds its file open, so Windows refuses to
    remove it. True when there was one: a start that neither got ready nor closed by itself."""
    folder, dead = os.path.join(updates, RUNNING), False
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    for name in names:
        path = os.path.join(folder, name)
        if name.startswith(version + "-") and path != _start["path"]:
            try:
                os.remove(path)
                dead = True
            except OSError:
                pass
    return dead


def ended():
    """This start is over without a failure: it got ready, or Biruni was closed. Touches its own file only (the
    updates may already be quiet while Biruni closes)."""
    f, path = _start["file"], _start["path"]
    _start.update(file=None, path=None)
    if f is not None:
        try:
            f.close()
            os.remove(path)
        except OSError:
            pass


def begin():
    """The first step of a staged copy (plugin.py), before anything that could fail. Never raises."""
    try:
        _begin()
    except Exception:  # noqa: BLE001 - the judge must never be what stops Biruni
        ended()


def _begin():
    updates = root()
    if not updates or _start["file"] is not None:
        return
    version = running_version(updates)
    state = read_state(updates)
    if not version or state.get("current") != version:
        return
    record = None if state.get("trial") else _probation(state, version)      # "trial" set: a fresh trial
    if not state.get("trial") and not record:
        return
    folder = os.path.join(updates, RUNNING)
    try:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{version}-{os.getpid()}-{os.urandom(4).hex()}")
        _start.update(file=open(path, "xb"), path=path)
    except OSError:
        return      # nothing can be counted: "trial" stays for pick() to judge
    died = _sweep(updates, version)
    if record:
        fails, back = int(record.get("fails") or 0) + died, record.get("back")
    else:
        # an update over one still unproven goes back past it
        unproven = _probation(state, state.get("previous"))
        if unproven:
            state["previous"] = unproven.get("back")
        fails, back = 0, state.get("previous")
    state["trial"] = False
    if fails >= LIMIT:      # from the next start the one before runs
        state["bad"] = (list(state.get("bad") or []) + [version])[-20:]
        state.update(current=back, previous=None)
        state.pop("probation", None)
    else:
        state["probation"] = {"version": version, "fails": fails, "back": back}
    try:
        write_state(updates, state)
    except OSError:
        ended()
        return
    if fails >= LIMIT:
        ended()


def healthy(others=False):
    """Biruni started well with the copy it runs: that copy is current and no longer on trial, whatever another window
    decided meanwhile. Copies other than it, the one before and a staged one are removed, unless ``others`` windows are
    open: they may run from any of them."""
    updates = root()
    if not updates or not os.path.isdir(updates):
        ended()
        return
    version = running_version(updates)
    state = read_state(updates)
    if not state:       # not there or unreadable this moment: judge nothing, delete nothing
        ended()
        return
    before = json.dumps(state, sort_keys=True)
    if version:
        if version in (state.get("bad") or []):
            state["bad"] = [v for v in state["bad"] if v != version]
        current = state.get("current")
        if current != version and (not current or parse_version(current) < parse_version(version)):
            state.update(previous=current, current=version)
        if state.get("current") == version:
            state["trial"] = False
        if _probation(state, version):
            del state["probation"]
    if json.dumps(state, sort_keys=True) != before:
        try:
            write_state(updates, state)
        except OSError:
            pass
    ended()
    if version:
        _sweep(updates, version)
    if others:
        return
    record = state.get("probation")
    keep = {state.get("current"), state.get("previous"), state.get("next"), version,
            record.get("version") if isinstance(record, dict) else None}
    for name in os.listdir(updates):
        p = os.path.join(updates, name)
        if os.path.isdir(p) and name not in keep and not name.startswith("_"):
            shutil.rmtree(p, ignore_errors=True)
