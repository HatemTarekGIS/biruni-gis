"""The door check («حجر الباب»): this PC never hands out a link or QR code to a phone page that Biruni did not
release.

Every page phones open (the bridge's p/, the dashboard's d/, the live map's s/, …) is a static file on one of
the vendor's public sites (SITES: biruni-gis.com and photos.biruni-gis.com). If a site were changed - a stolen
account, a wrong push - every office would hand its phones a changed page, silently. So:

  * When the pages are built (scripts/build_bridge_page.py), ``write_release`` lists every file of each site
    with its SHA-256 in ``release.json`` and signs it (``release.sig``, Ed25519 hex) with the same key that signs
    Biruni's updates (_secrets/update-signing.key; its public half is version.UPDATE_KEY, shipped in Biruni).
  * Before a link to such a page is shown, ``check_door`` picks the site from ``SITES`` (or ``site``), fetches the
    live page (using the directory URL for ``index.html`` pages) and the live ``release.json``, checks the signature
    against the shipped key and the page's SHA-256 against the list.
    ok -> the link is shown; changed / not signed -> it is not, unless the owner says "show anyway";
    offline -> it is shown, marked "not checked" (phones that already opened the page use their own copy).

What it does NOT do (say so): it checks the page at the moment this PC shows a link. A phone that already
cached a bad page, or that opens the page later after a new change, is not protected by this check; a page
served differently to one phone than to this PC is not seen; and whoever holds the update-signing key can sign a
bad page (protecting that key from one person is idea G12, which was dropped).
"""
import concurrent.futures
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request

SITE = "https://biruni-gis.com/"
SITES = (SITE, "https://photos.biruni-gis.com/")
FORMAT = "biruni-release"
RELEASE, SIG, SIGS = "release.json", "release.sig", "release.sigs"
SIG_PREFIX = b"biruni-release-1\n"   # what release.sigs signs, in front of release.json (as manifest.sigs does)
# files that belong to a page and are checked with it, in parallel (the phone page and its offline worker, scanner
# worker, scanner wasm and manifest): a site changed under a good index.html is seen too
GROUPS = {"p/index.html": ("p/sw.js", "p/scan.js", "p/zxing_reader.wasm", "p/manifest.webmanifest")}
TTL = 300                 # a verdict is reused this many seconds
TIMEOUT = 6
SKIP_DIRS = ("__pycache__", ".git")

_cache = {}               # (site, rel) -> (monotonic time, verdict)
_rel_cache = {}           # site -> (monotonic time, release dict or exception text)
_lock = threading.Lock()


# ---- the release list (build side) --------------------------------------------------------------------------------
def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def list_files(folder):
    out = {}
    for d, dirs, names in os.walk(folder):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for n in sorted(names):
            rel = os.path.relpath(os.path.join(d, n), folder).replace(os.sep, "/")
            if rel in (RELEASE, SIG, SIGS) or n == ".git":   # a git worktree's pointer file is not part of the site
                continue
            with open(os.path.join(d, n), "rb") as f:
                out[rel] = sha256_bytes(f.read())
    return out


def _previous_seq(folder):
    try:
        with open(os.path.join(folder, RELEASE), "rb") as f:
            return int(json.loads(f.read().decode("utf-8")).get("seq") or 0)
    except (OSError, ValueError, TypeError, AttributeError):
        return 0


def write_release(folder, seed, version=None, more_seeds=()):
    """Write folder/release.json (every file and its SHA-256, and a ``seq`` that only goes up), folder/release.sig (the
    first key over the raw list: what PCs of today check) and folder/release.sigs (every key over SIG_PREFIX + list).
    -> the release dict"""
    from . import crypto

    seeds = [seed, *more_seeds]
    rel = {"format": FORMAT, "version": version or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "seq": max(int(time.time()), _previous_seq(folder) + 1),   # a copy of the list that is older is refused
           "files": list_files(folder)}
    data = json.dumps(rel, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8")
    with open(os.path.join(folder, RELEASE), "wb") as f:
        f.write(data)
    with open(os.path.join(folder, SIG), "w", encoding="ascii") as f:
        f.write(crypto.sign(seed, data).hex())
    sigs = {"sigs": [{"k": crypto.public_key(sd).hex()[:16], "s": crypto.sign(sd, SIG_PREFIX + data).hex()}
                     for sd in seeds]}
    with open(os.path.join(folder, SIGS), "w", encoding="ascii") as f:
        json.dump(sigs, f, indent=0)
    return rel


def sign_folder(folder, key_path, more_key_paths=()):
    """Sign a built site with the update-signing key file (a plain hex seed as before, or a protected one: asks for
    its passphrase) and with every further key file that exists. -> the release dict"""
    from . import crypto

    def seed_of(path):
        loader = getattr(crypto, "load_signing_seed", None)
        if loader is not None:
            return loader(path)
        with open(path, encoding="ascii") as f:
            return bytes.fromhex(f.read().strip())

    more = [seed_of(p) for p in more_key_paths if os.path.isfile(p)]
    return write_release(folder, seed_of(key_path), more_seeds=more)


# ---- the check (PC side) ------------------------------------------------------------------------------------------
def shipped_key():
    try:
        from ..version import UPDATE_KEY

        return UPDATE_KEY
    except Exception:  # noqa: BLE001
        return ""


def shipped_keys():
    """The public keys that may sign the sites: version.SITE_KEYS when there are any, else UPDATE_KEYS (then the one
    UPDATE_KEY); keys in UPDATE_KEYS_REVOKED never."""
    try:
        from .. import version

        keys = [str(k).lower() for k in (getattr(version, "SITE_KEYS", ()) or getattr(version, "UPDATE_KEYS", ()) or ())]
        revoked = {str(k).lower() for k in getattr(version, "UPDATE_KEYS_REVOKED", ())}
    except Exception:  # noqa: BLE001
        keys, revoked = [], set()
    if not keys and shipped_key():
        keys = [shipped_key().lower()]
    return [k for k in keys if k and k not in revoked]


def _keys_of(public_hex):
    if public_hex is None:
        return shipped_keys()
    if isinstance(public_hex, str):
        return [public_hex] if public_hex else []
    return [k for k in public_hex if k]


# the highest ``seq`` seen for each site: a release list with a lower one was served from an old copy
_seq_mem = {}
USE_SETTINGS = True   # the highest seq is kept in QgsSettings (tests keep it in memory only)


def seq_seen(site):
    try:
        if not USE_SETTINGS:
            raise ImportError
        from qgis.core import QgsSettings

        v = QgsSettings().value("biruni/door/seq/" + site, 0)
        return max(int(v or 0), _seq_mem.get(site, 0))
    except Exception:  # noqa: BLE001 - no QGIS (a build script, a test)
        return _seq_mem.get(site, 0)


def seq_remember(site, seq):
    _seq_mem[site] = max(_seq_mem.get(site, 0), int(seq))
    try:
        if not USE_SETTINGS:
            return
        from qgis.core import QgsSettings

        QgsSettings().setValue("biruni/door/seq/" + site, _seq_mem[site])
    except Exception:  # noqa: BLE001
        pass


def site_of(url):
    """The Biruni site prefix that ``url`` starts with, or None when not on any known site."""
    u = str(url or "")
    for s in SITES:
        if u.startswith(s):
            return s
    return None


def rel_of(url, site=SITE):
    """The file a page URL serves, relative to the site ("p/index.html"), or None when not on the site."""
    u = str(url or "").split("#", 1)[0].split("?", 1)[0]
    if not u.startswith(site):
        return None
    rel = u[len(site):]
    if rel == "" or rel.endswith("/"):
        rel += "index.html"
    return rel


def _fetch(url, timeout):
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(url + sep + "door=" + secrets.token_hex(6),
                                 headers={"User-Agent": "BiruniGIS-door", "Cache-Control": "no-cache",
                                          # not "text/html": a CDN may then add its own beacon to the page
                                          "Accept": "*/*", "Accept-Encoding": "identity"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _verify(data, sig_hex, public_hex):
    from . import crypto

    try:
        return bool(public_hex) and crypto.verify(bytes.fromhex(public_hex), bytes.fromhex(sig_hex.strip()), data)
    except (ValueError, TypeError):
        return False


def _verified(data, sig_hex, sigs_text, keys):
    """True when release.sigs (any entry, over SIG_PREFIX + list) or release.sig (over the raw list) is by one of ``keys``."""
    if sigs_text:
        try:
            entries = json.loads(sigs_text)["sigs"]
        except (ValueError, KeyError, TypeError):
            entries = []
        for e in (entries if isinstance(entries, list) else [])[:8]:
            if not isinstance(e, dict):
                continue
            k, sg = str(e.get("k") or "").lower(), str(e.get("s") or "")
            if len(k) >= 16 and any(pub.lower().startswith(k) and _verify(SIG_PREFIX + data, sg, pub) for pub in keys):
                return True
    return bool(sig_hex) and any(_verify(data, sig_hex, pub) for pub in keys)


def _release(site, public_hex, fetch, timeout):
    """The site's signed release list -> dict; raises _Unsigned / _Offline. ``public_hex``: a key or a list of keys."""
    keys = _keys_of(public_hex)
    try:
        data = fetch(site + RELEASE, timeout)
        try:
            sigs = fetch(site + SIGS, timeout).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:   # a site that only has the one signature (an older release)
            if e.code != 404:
                raise
            sigs = ""
        try:
            sig = fetch(site + SIG, timeout).decode("ascii", "replace")
        except urllib.error.HTTPError as e:
            if e.code != 404 or not sigs:
                raise
            sig = ""
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise _Unsigned("the site has no signed release list") from e
        raise _Answered(e.code) from e
    except Exception as e:  # noqa: BLE001 - no network, DNS, timeout
        raise _Offline(str(e)) from e
    if not _verified(data, sig, sigs, keys):
        raise _Unsigned("the release list is not signed by Biruni's key")
    try:
        rel = json.loads(data.decode("utf-8"))
    except ValueError as e:
        raise _Unsigned("the release list cannot be read") from e
    if rel.get("format") != FORMAT or not isinstance(rel.get("files"), dict):
        raise _Unsigned("not a release list")
    return rel


class _Unsigned(Exception):
    pass


class _Offline(Exception):
    pass


class _Changed(Exception):
    pass


class _Answered(Exception):
    """The site answered, with an error: that is not "no network", and whoever controls the site chooses it."""

    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.code = code


def check_door(page_url, site=None, public_hex=None, timeout=TIMEOUT, fetch=None, fresh=False):
    """Is the page this link opens one that Biruni released?
    -> {"state": "ok" | "changed" | "unsigned" | "offline" | "other", "page": rel, "why": text, "version": …}
    "other": the link is not on a vendor site (a page of this PC, a LAN address): nothing to check.
    ``site`` defaults to the matching prefix in SITES."""
    site = site or site_of(page_url)
    rel = rel_of(page_url, site) if site else None
    if rel is None:
        return {"state": "other", "page": None, "why": "", "version": None}
    key = (site, rel)
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and not fresh and now - hit[0] < TTL:
            return dict(hit[1])
    fetch = fetch or _fetch
    v = {"state": "ok", "page": rel, "why": "", "version": None}
    try:
        with _lock:
            rc = _rel_cache.get(site)
        if rc and not fresh and now - rc[0] < TTL:
            rel_list = rc[1]
        else:
            rel_list = _release(site, public_hex, fetch, timeout)
            with _lock:
                _rel_cache[site] = (now, rel_list)
        v["version"] = rel_list.get("version")
        seq = rel_list.get("seq")
        if isinstance(seq, int) and not isinstance(seq, bool) and seq < seq_seen(site):
            raise _Changed("the release list is older than one seen before (an old copy of the site)")
        # Cloudflare Pages answers /p/index.html with a 308 redirect; fetch the directory URL instead.
        def fetch_one(name):
            fetch_rel = name[:-len("index.html")] if name == "index.html" or name.endswith("/index.html") else name
            try:
                return fetch(site + fetch_rel, timeout)
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise _Answered(e.code) from e
                return None
            except Exception as e:  # noqa: BLE001
                raise _Offline(str(e)) from e

        listed = rel_list["files"]
        group = [g for g in GROUPS.get(rel, ()) if g in listed]
        names = [rel, *group]
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(names)) as ex:
            bodies = dict(zip(names, ex.map(fetch_one, names)))
        page = bodies[rel]
        if page is None:
            raise _Unsigned("the page is not on the site")
        want = listed.get(rel)
        if want is None:
            v.update(state="changed", why="the page is not in the signed release list")
        elif want != sha256_bytes(page):
            v.update(state="changed", why="the page differs from the released one")
        else:
            for g in group:
                if bodies[g] is None or listed[g] != sha256_bytes(bodies[g]):
                    v.update(state="changed", why="a file of the page (%s) differs from the released one" % g)
                    break
        if v["state"] == "ok" and isinstance(seq, int) and not isinstance(seq, bool):
            seq_remember(site, seq)
    except _Changed as e:
        v.update(state="changed", why=str(e))
    except _Unsigned as e:
        v.update(state="unsigned", why=str(e))
    except _Offline as e:
        v.update(state="offline", why=str(e))
    except _Answered as e:
        v.update(state="unsigned", why=str(e), answer=e.code)
    if v["state"] != "offline" and "answer" not in v:  # an error answer may pass: ask the site again next time
        with _lock:
            _cache[key] = (now, dict(v))
    return v


def prewarm(page_url):
    """Start the check in the background so that the link shows at once later."""
    threading.Thread(target=lambda: check_door(page_url), daemon=True).start()


def forget():
    with _lock:
        _cache.clear()
        _rel_cache.clear()


# ---- the gate (Qt): used where a link or a QR code is shown ---------------------------------------------------------
LAST = {}   # page rel -> last verdict (the panels may show "not checked")


def door_ok(parent, page_url, wait=8.0, check=None):
    """True when the link may be shown. Checks in a thread (the window keeps painting, at most ``wait`` s);
    a changed, unsigned or unanswered (error) page asks the owner. No network or not on the vendor site -> True."""
    box = {}
    fn = check or check_door

    def run():
        try:
            box["v"] = fn(page_url)
        except Exception as e:  # noqa: BLE001 - a bug here must never hide the owner's links
            box["v"] = {"state": "offline", "page": None, "why": str(e), "version": None}

    t = threading.Thread(target=run, daemon=True)
    t.start()
    try:
        from qgis.PyQt.QtWidgets import QApplication

        end = time.monotonic() + wait
        while t.is_alive() and time.monotonic() < end:
            QApplication.processEvents()
            t.join(0.03)
    except Exception:  # noqa: BLE001 - no Qt (tests)
        t.join(wait)
    v = box.get("v") or {"state": "offline", "page": None, "why": "the check took too long", "version": None}
    LAST[v.get("page")] = v
    if v["state"] in ("ok", "other", "offline"):
        return True
    return ask_owner(parent, v)


def ask_owner(parent, v):
    try:
        from qgis.PyQt.QtWidgets import QMessageBox

        from ..i18n import tr
    except Exception:  # noqa: BLE001
        return False
    if v["state"] == "changed":
        text = tr("The phone page on Biruni's site ({page}) is not the one Biruni released. Someone may have changed "
                  "the site. The link and QR code are not shown, so that no phone opens a page that may steal its "
                  "data.").format(page=v.get("page") or "")
    elif v.get("answer"):
        text = tr("Biruni's site answered with an error ({why}), so the phone page could not be checked. Try again "
                  "later. The link and QR code are not shown unless you choose to show them.").format(
            why=v.get("why", ""))
    else:
        text = tr("The phone pages on Biruni's site are not signed by Biruni's key ({why}). The link and QR code "
                  "are not shown, so that no phone opens a page that may steal its data.").format(why=v.get("why", ""))
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(tr("The phone page could not be trusted"))
    box.setText(text)
    anyway = box.addButton(tr("Show anyway (I understand)"), QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(tr("Don't show"), QMessageBox.ButtonRole.RejectRole)
    box.exec()
    return box.clickedButton() is anyway
