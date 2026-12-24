"""Accounts of a dashboard: who may open it from a printed live paper's QR code (or any link) without a card.

* A visitor: anyone who scans the paper. The dashboard's visitor template decides what a visitor sees (default:
  the map only, coloured by its style field, with no labels, no popup fields and no numbers). Off by default
  for a dashboard until the owner turns it on in "Accounts…".
* A user: a username and a password set on this PC. Each user has a template of their own: widgets, hidden
  fields, a zone (polygon, EPSG:4326 WKT), forced filters, how long a sign-in lasts, and whether the account
  is turned off.

Passwords are never kept: only scrypt(password, a salt of the user's own) — compared in constant time. A new password
needs 8 characters (older, shorter ones still sign in). After 5 wrong passwords for a username from one source (the
phone's address for the LAN link, "bridge" for the anywhere link, "local" for the preview) in 5 minutes that username
is locked for that source, 5 minutes the first time and longer each time after (10, 20, 40, 60); 20 wrong passwords
for a username from all sources in 15 minutes lock it everywhere for 5 minutes. A session may try at most once a
second and 20 times in all. Nothing about the tries is written to disk (a stranger must not cause writes).

A good sign-in (or a visitor) gets a card (cards.py) signed by this PC like any other card, short-lived, that is
not added to the project's list of issued cards (visitors would fill it). Signing out revokes that card. The card
also carries the "generation" of the record it was made from: when the account is removed, turned off or changed (or
visitors are turned off), the card ends at once (ended), on pages that are open too.
Stored in the project's own entries (like the papers), per dashboard: {dash: {"users": {...}, "visitor": {...}}}.
"""
import hashlib
import hmac
import json
import secrets
import time
import weakref

from qgis.core import QgsGeometry, QgsProject

from ..secure import crypto
from . import cards, model

ENTRY = "accounts"
MIN_PASSWORD = 8
LOCK_TRIES = 5
LOCK_WINDOW = 300
LOCK_FOR = 300
LOCK_STEPS = (300, 600, 1200, 2400, 3600)     # the lock time grows with each lock of the same key
LOCK_QUIET = 24 * 3600                        # a day without a lock: back to the first step
ALL_TRIES = 20                                # failures for one username from every source ...
ALL_WINDOW = 900                              # ... in this time lock it everywhere ...
ALL_FOR = 300                                 # ... for this long
MAX_KEYS = 5000                               # the tables never grow past this
SESSION_MAX = 20
VISITOR_HOURS = 6
USER_HOURS = 12
_SCRYPT = dict(n=1 << 14, r=8, p=1, maxmem=64 << 20, dklen=32)
_ATTEMPTS = {}
_FAILS = {}          # (dash, username, source) -> [times]
_LOCKED = {}         # (dash, username, source) -> until
_LEVEL = {}          # (dash, username, source) -> (locks so far, time of the last one)
_ALL_FAILS = {}      # (dash, username) -> [times], every source
_ALL_LOCKED = {}     # (dash, username) -> until, every source
_SHORT = set()       # (dash, username): signed in with a password shorter than MIN_PASSWORD (in memory only)


listeners = weakref.WeakSet()     # objects with check_cards(), told when a record here changes (the services)
_parsed = ["", {}]                # the last entry read and what it held: it is read at every push of every viewer


class AccountError(Exception):
    """why: no visitors | bad login | locked | slow down | disabled | no dashboard"""

    def __init__(self, why, wait=0):
        super().__init__(why)
        self.why = why
        self.wait = int(wait)


def _project(project=None):
    return project or QgsProject.instance()


def norm_user(name):
    return " ".join(str(name or "").strip().lower().split())[:64]


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    h = hashlib.scrypt(str(password).encode("utf-8"), salt=salt, **_SCRYPT)
    return salt.hex(), h.hex()


def check_password(password, salt_hex, hash_hex):
    try:
        _s, h = hash_password(password, bytes.fromhex(salt_hex))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(h, str(hash_hex))


# ---- storage -----------------------------------------------------------------------------------------------------
def load(dash_id, project=None):
    allv = model._entries(_project(project), ENTRY)
    v = allv.get(dash_id) or {}
    return {"users": dict(v.get("users") or {}), "visitor": dict(v.get("visitor") or {"on": False})}


def save(dash_id, value, project=None):
    project = _project(project)
    allv = model._entries(project, ENTRY)
    allv[dash_id] = {"users": value.get("users") or {}, "visitor": value.get("visitor") or {"on": False}}
    model._put_entries(project, ENTRY, allv)
    for x in list(listeners):
        try:
            x.check_cards()
        except RuntimeError:      # a service Qt already deleted
            listeners.discard(x)


def _peek(dash_id, project):
    """The stored record of a dashboard, to read only (parsed once for as long as it does not change)."""
    raw, ok = _project(project).readEntry(model.SCOPE, ENTRY, "")
    if not ok:
        return {}
    if raw != _parsed[0]:
        _parsed[:] = [raw, model._entries(_project(project), ENTRY)]
    return _parsed[1].get(dash_id) or {}


_ACCESS = ("gen", "user", "salt", "hash", "widgets", "hide", "zone", "filters", "hours", "disabled", "on")


def generation(rec):
    """What a card was made from: it changes with every change of the record (also one by an older Biruni, which
    keeps "gen" as it was)."""
    return hashlib.sha256(crypto.canonical({k: rec.get(k) for k in _ACCESS})).hexdigest()[:16]


def _stamped(rec, old):
    """``rec`` with a new "gen" when it differs from ``old``: turning something off and on again must not bring the
    cards made before back."""
    same = old and all(rec.get(k) == old.get(k) for k in _ACCESS if k != "gen")
    if not same:
        rec["gen"] = secrets.token_hex(4)
    return rec


def ended(card, project=None):
    """Why a visitor's or a user's card is no longer good ("" while it is): removed | disabled | off | changed.
    Cards of other kinds (issued by hand) are not an account's and are not looked at here."""
    acct = str((card or {}).get("acct") or "")
    if not acct:
        return ""
    acc = _peek(card.get("dash"), project)
    if acct == "visitor":
        rec = acc.get("visitor") or {}
        if not rec.get("on"):
            return "off"
    elif acct.startswith("user:"):
        rec = (acc.get("users") or {}).get(acct[5:])
        if not rec:
            return "removed"
        if rec.get("disabled"):
            return "disabled"
    else:
        return "changed"
    return "" if card.get("gen") == generation(rec) else "changed"


def _template(widgets="*", hide=(), zone=None, filters=None, hours=USER_HOURS):
    if zone:
        g = QgsGeometry.fromWkt(zone)
        if g.isNull() or g.isEmpty():
            raise ValueError("the zone is not a geometry")
        zone = g.asWkt(7)
    return {"widgets": widgets if widgets == "*" else [str(w) for w in widgets],
            "hide": sorted({str(h) for h in hide or ()}), "zone": zone or None, "filters": filters or None,
            "hours": max(0.25, min(24 * 30, float(hours or USER_HOURS)))}


def set_user(dash_id, username, password=None, name="", widgets="*", hide=(), zone=None, filters=None,
             hours=USER_HOURS, disabled=False, project=None):
    """Add or change a user (password None keeps the old one; a new user needs one)."""
    u = norm_user(username)
    if not u:
        raise ValueError("a username is needed")
    acc = load(dash_id, project)
    old = acc["users"].get(u) or {}
    rec = dict(old)
    rec.update(_template(widgets, hide, zone, filters, hours))
    rec.update({"user": u, "name": str(name or username)[:80], "disabled": bool(disabled)})
    if password is not None:
        if len(str(password)) < MIN_PASSWORD:
            raise ValueError("the password is too short (%d characters at least)" % MIN_PASSWORD)
        rec["salt"], rec["hash"] = hash_password(password)
    elif not old.get("hash"):
        raise ValueError("a new user needs a password")
    acc["users"][u] = _stamped(rec, old)
    save(dash_id, acc, project)
    return rec


def remove_user(dash_id, username, project=None):
    acc = load(dash_id, project)
    acc["users"].pop(norm_user(username), None)
    save(dash_id, acc, project)


def set_visitor(dash_id, on=True, widgets=None, hide=None, zone=None, filters=None, hours=VISITOR_HOURS, project=None,
                definition=None):
    """The visitor template. widgets/hide None = the default (the maps only, coloured, nothing else)."""
    acc = load(dash_id, project)
    d = definition or _def(dash_id, project)
    if widgets is None:
        widgets = [w["id"] for w in (d or {}).get("widgets") or [] if w.get("type") in ("map", "choropleth")]
    default = hide is None
    if default:
        hide = visitor_hide(d, project)
    rec = _template(widgets, hide, zone, filters, hours)
    rec["on"], rec["explicit"] = bool(on), not default
    old = acc["visitor"]
    if old.get("gen"):
        rec["gen"] = old["gen"]
    acc["visitor"] = _stamped(rec, old)
    save(dash_id, acc, project)
    return rec


def _def(dash_id, project=None):
    try:
        return model.get(_project(project), dash_id)
    except Exception:  # noqa: BLE001
        return None


def _layer_fields(layer_id, project):
    lyr = _project(project).mapLayer(layer_id)
    try:
        return [f.name() for f in lyr.fields()]
    except AttributeError:
        return []


def visitor_hide(d, project=None):
    """Every field of the dashboard's sources except those that colour its maps (style.field): no labels, no popup
    fields, no numbers by other fields reach a visitor."""
    if not d:
        return []
    keep, out = set(), set()
    for w in d.get("widgets") or []:
        o = w.get("options") or {}
        for lay in o.get("layers") or []:
            f = (lay.get("style") or {}).get("field")
            if f:
                keep.add(f)
        f = (w.get("style") or {}).get("by") or (w.get("style") or {}).get("field")
        if f:
            keep.add(f)
    for src in (d.get("sources") or {}).values():
        out.update(_layer_fields(src.get("layer"), project))
    return sorted(out - keep)


# ---- cards for visitors and users --------------------------------------------------------------------------------
def _card(dash_id, name, t, exp, kind, gen=None):
    """A signed card from template t, NOT added to the project's list of issued cards."""
    now = time.time()
    payload = {"v": 1, "id": model.new_id("c"), "dash": dash_id, "name": str(name or "")[:80],
               "widgets": t.get("widgets", "*"), "hide": list(t.get("hide") or []), "zone": t.get("zone"),
               "filters": t.get("filters"), "input": False, "iat": round(now, 3), "exp": round(float(exp), 3),
               "acct": kind, "gen": gen or generation(t)}
    body = crypto.canonical(payload)
    sig = crypto.sign(cards.seed(), body)
    return f"{cards.PREFIX}.{cards.b64u(body)}.{cards.b64u(sig)}", payload


def _visitor_hide_now(v, d, project):
    """What the visitor template hides today: when the list is the default it is worked out again, so a layer added
    since it was saved is kept back too."""
    hide = set(v.get("hide") or ())
    return hide if v.get("explicit") else hide | set(visitor_hide(d, project))


def visitor_card(dash_id, project=None):
    v = load(dash_id, project)["visitor"]
    if not v.get("on"):
        raise AccountError("no visitors")
    exp = time.time() + float(v.get("hours") or VISITOR_HOURS) * 3600
    now = dict(v, hide=sorted(_visitor_hide_now(v, _def(dash_id, project), project)))
    return _card(dash_id, "Visitor", now, exp, "visitor", generation(v))


def outdated(card, definition, project=None):
    """A visitor's card made before a layer was added shows columns of it that a new card keeps back."""
    if (card or {}).get("acct") != "visitor":
        return False
    v = _peek(card.get("dash"), project).get("visitor") or {}
    return not _visitor_hide_now(v, definition, project) <= set(card.get("hide") or ())


def card_key(card):
    """The key under which what a card sees is remembered (history, last values): a visitor card is new on every
    request, so visitors share one key per template; a user keeps one key across sign-ins; any other card its id."""
    if not card:
        return "preview"
    acct = str(card.get("acct") or "")
    if acct == "visitor":
        return "v:" + _content_hash(card)
    if acct.startswith("user:"):
        return "u:" + acct[5:]
    return str(card.get("id") or "preview")


def content_key(card):
    """What the numbers of a card depend on (never which card it is): the key of the service's cache of results.
    Visitor and user cards are made again on every sign-in, so they are told apart by their template."""
    if not card:
        return "preview"
    if card.get("acct"):
        return "t:" + _content_hash(card)
    return str(card.get("id") or "preview")


def _content_hash(card):
    body = crypto.canonical({k: card.get(k) for k in ("dash", "widgets", "hide", "zone", "filters")})
    return hashlib.sha256(body).hexdigest()[:16]


def _stamp(v):
    """The latest time a table entry holds: a lock's end, the last of a list of failures, the time of the last lock."""
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, tuple):
        return v[1]
    return v[-1] if v else 0


def _trim(table, keep, now):
    """Keep a table of tries at MAX_KEYS: entries older than ``keep`` seconds go first, then the oldest."""
    if len(table) <= MAX_KEYS:
        return
    for k in [k for k, v in table.items() if _stamp(v) < now - keep]:
        table.pop(k, None)
    if len(table) > MAX_KEYS:
        for k in sorted(table, key=lambda k: _stamp(table[k]))[:len(table) - MAX_KEYS]:
            table.pop(k, None)


def _locked(key, now, table=None):
    table = _LOCKED if table is None else table
    until = table.get(key, 0)
    if until > now:
        return until - now
    table.pop(key, None)
    return 0


def _lock(key, now):
    """Lock one (dash, user, source): longer each time, back to the first step after a quiet day."""
    level, last = _LEVEL.get(key, (0, 0))
    if now - last > LOCK_QUIET:
        level = 0
    wait = LOCK_STEPS[min(level, len(LOCK_STEPS) - 1)]
    _LEVEL[key] = (level + 1, now)
    _LOCKED[key] = now + wait
    _FAILS.pop(key, None)
    _trim(_LOCKED, 0, now)
    _trim(_LEVEL, LOCK_QUIET, now)
    return wait


def locked_users(dash_id, now=None):
    """Usernames of a dashboard that are locked now (for any source)."""
    now = time.time() if now is None else now
    out = {k[1] for k, until in list(_LOCKED.items()) if k[0] == dash_id and until > now}
    out |= {k[1] for k, until in list(_ALL_LOCKED.items()) if k[0] == dash_id and until > now}
    return out


def unlock(dash_id, username):
    """The owner lets a locked username try again (every source)."""
    u = norm_user(username)
    for table in (_FAILS, _LOCKED, _LEVEL):
        for k in [k for k in table if k[0] == dash_id and k[1] == u]:
            table.pop(k, None)
    _ALL_FAILS.pop((dash_id, u), None)
    _ALL_LOCKED.pop((dash_id, u), None)


def short_users(dash_id):
    """Usernames that signed in with a password shorter than MIN_PASSWORD since Biruni started."""
    return {u for d, u in _SHORT if d == dash_id}


def login(dash_id, username, password, project=None, now=None, session=None, source=None):
    """(card text, payload) for a good username + password; AccountError otherwise. session: any object; it
    gets a counter so one connection cannot try forever. source: where the try comes from (the phone's address,
    "bridge" or "local"); a lock holds for one source, so a stranger cannot lock the owner's own sign-in."""
    now = time.time() if now is None else now
    if session is not None:
        tries = getattr(session, "_acct_tries", [])
        if tries and now - tries[-1] < 1.0:
            raise AccountError("slow down", 1)
        if len(tries) >= SESSION_MAX:
            raise AccountError("locked", LOCK_FOR)
        session._acct_tries = tries + [now]
    recent = [t for t in _ATTEMPTS.get(dash_id, ()) if 0 <= now - t < 10]
    if len(recent) >= 10:
        raise AccountError("slow down", max(1, 10 - int(now - recent[0])))
    _ATTEMPTS[dash_id] = recent + [now]
    u = norm_user(username)
    source = str(source or "local")[:80]
    key = (dash_id, u, source)
    wait = max(_locked(key, now), _locked((dash_id, u), now, _ALL_LOCKED))
    if wait:
        raise AccountError("locked", wait)
    rec = load(dash_id, project)["users"].get(u)
    ok = bool(rec) and check_password(password, rec.get("salt", ""), rec.get("hash", ""))
    if not rec:                      # the same work for an unknown name: the time does not tell which names exist
        hash_password(password, b"\0" * 16)
    if not ok:
        fails = [t for t in _FAILS.get(key, []) if now - t < LOCK_WINDOW] + [now]
        _FAILS[key] = fails
        _trim(_FAILS, LOCK_WINDOW, now)
        every = [t for t in _ALL_FAILS.get((dash_id, u), []) if now - t < ALL_WINDOW] + [now]
        _ALL_FAILS[(dash_id, u)] = every
        _trim(_ALL_FAILS, ALL_WINDOW, now)
        if len(every) >= ALL_TRIES:
            _ALL_LOCKED[(dash_id, u)] = now + ALL_FOR
            _ALL_FAILS.pop((dash_id, u), None)
            _trim(_ALL_LOCKED, 0, now)
            raise AccountError("locked", ALL_FOR)
        if len(fails) >= LOCK_TRIES:
            raise AccountError("locked", _lock(key, now))
        raise AccountError("bad login")
    if rec.get("disabled"):
        raise AccountError("disabled")
    _FAILS.pop(key, None)
    _LEVEL.pop(key, None)
    _ALL_FAILS.pop((dash_id, u), None)
    if len(str(password)) < MIN_PASSWORD:
        _SHORT.add((dash_id, u))
    else:
        _SHORT.discard((dash_id, u))
    exp = now + float(rec.get("hours") or USER_HOURS) * 3600
    return _card(dash_id, rec.get("name") or u, rec, exp, "user:" + u)


def logout(card_payload, project=None):
    if card_payload and card_payload.get("id"):
        try:
            cards.revoke(card_payload["id"], card_payload.get("dash", ""), project)
        except Exception:  # noqa: BLE001
            pass


# ---- stable addresses for printed papers ---------------------------------------------------------------------------
_STABLE_KEYS = {"lan": "biruni/dashboard/paper-lan-token", "bridge": "biruni/dashboard/paper-bridge-key"}


_temporary = {}


def _needs_address(kind):
    project = _project()
    if any(a.get("users") for a in model._entries(project, ENTRY).values()):
        return True
    marker = "#k=" if kind == "bridge" else "/d/"
    return any(marker in (p.get("url") or "") for p in model._entries(project, "papers").values())


def address(kind, make):
    if _needs_address(kind):
        return stable(kind, make)
    value = make()
    _temporary[kind] = value
    return value


def finish_address(kind, value):
    """A first account or live paper may have been created while sharing."""
    if _temporary.get(kind) == value:
        del _temporary[kind]
        if _needs_address(kind):
            stable(kind, lambda: value, fresh=True)


def stable(kind, make, fresh=False):
    """A value kept (encrypted) for this Windows user, so the addresses printed on papers keep working when the
    sharing is started again. kind: lan | bridge; make(): a new value."""
    from qgis.core import QgsSettings

    from ..field_photos.tunnel import protect, unprotect

    s = QgsSettings()
    try:
        v = unprotect(s.value(_STABLE_KEYS[kind], "") or "") or ""
    except Exception:  # noqa: BLE001
        v = ""
    if fresh or not v:
        v = make()
        s.setValue(_STABLE_KEYS[kind], protect(v))
    return v


def reset_stable():
    """A new paper address: forget the kept LAN token, bridge key and the PC identity that goes with the key. Papers
    printed before stop reaching live data (their QR codes carry the old ones); the next sharing makes new ones.
    -> the kinds that were reset"""
    from qgis.core import QgsSettings

    from ..field_photos.tunnel import unprotect

    s = QgsSettings()
    _temporary.clear()
    done = []
    for kind, name in _STABLE_KEYS.items():
        v = ""
        try:
            v = unprotect(s.value(name, "") or "") or ""
        except Exception:  # noqa: BLE001
            pass
        if kind == "bridge" and v:
            from ..field_photos.bridge import forget_identity

            forget_identity(v)
        if s.contains(name):
            s.remove(name)
            done.append(kind)
    return done


def summary(dash_id, project=None):
    acc = load(dash_id, project)
    return {"visitor": bool(acc["visitor"].get("on")),
            "users": [{k: u.get(k) for k in ("user", "name", "disabled", "hours")} for u in acc["users"].values()]}


def dumps(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True)
