"""The dashboards published from this PC (the always-on kind: a sealed file in the user's own Google Drive): for each project and
dashboard, the file's id, its key and password (both encrypted for this Windows user), the last revision, the Drive file and what
was chosen, so a new version keeps the same link. The same idea as pubmap/maps.py, with the dashboard in the key."""
import json
import os

from qgis.core import QgsProject, QgsSettings

from ..pubmap import pack
from ..secure import crypto

SETTING = "biruni/pubdash/items"
MAX_ITEMS = 300
CHOICES = {"mode": "rows", "include": [], "days": 0, "auto": 0, "title": "", "by": ""}      # what the user chose last time
MORE = {"file": "", "state": "", "pubs": [], "pub": "", "when": 0}     # Drive file id; live | paused | ""; times of the day's uploads;
#                                                          the signer; the last upload
KEPT = ("id", "rev", *CHOICES, *MORE)


def _all():
    try:
        d = json.loads(QgsSettings().value(SETTING, "") or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _slot(project, dash_id):
    p = (project or QgsProject.instance()).fileName()
    return (os.path.normcase(os.path.abspath(p)) + "|" + dash_id) if p and dash_id else ""


def new():
    return {"id": pack.new_id(), "key": crypto.random_key(), "rev": 0, "password": "", **CHOICES, **MORE, "pubs": [], "include": []}


def load(dash_id, project=None):
    """The published state of a dashboard. -> dict(id, key: bytes, password, rev, ...); a new one when there is none."""
    from ..field_photos.tunnel import unprotect

    d = _all().get(_slot(project, dash_id))
    try:
        key = crypto.unb64(unprotect(d["key"]))
        if len(key) != 32:                # another Windows user: the key cannot be read here
            return new()
        m = new()
        m.update({k: d[k] for k in ("id", "rev") if k in d}, key=key)
        for k, v in {**CHOICES, **MORE}.items():
            if isinstance(d.get(k), type(v)) or (k == "when" and isinstance(d.get(k), (int, float))):
                m[k] = d[k]
        if d.get("pw"):
            m["password"] = unprotect(d["pw"]) or ""
        return m
    except (TypeError, KeyError, ValueError, AttributeError):
        return new()


def save(item, dash_id, project=None):
    """Keep it (a project that was never saved has no name to keep it under). -> kept?"""
    from ..field_photos.tunnel import protect

    slot, key = _slot(project, dash_id), protect(crypto.b64(item["key"]))
    if not slot or not key:
        return False
    pw = protect(item["password"]) if item.get("password") else ""
    if item.get("password") and not pw:
        return False                      # a password that cannot be kept safely is not kept at all
    d = _all()
    d.pop(slot, None)                     # the newest last
    d[slot] = {**{k: item.get(k, CHOICES.get(k, MORE.get(k))) for k in KEPT}, "key": key, "pw": pw}
    for old in list(d)[:-MAX_ITEMS]:
        del d[old]
    QgsSettings().setValue(SETTING, json.dumps(d, ensure_ascii=False))
    return True


def forget(dash_id, project=None):
    d = _all()
    d.pop(_slot(project, dash_id), None)
    QgsSettings().setValue(SETTING, json.dumps(d, ensure_ascii=False))


def fresh(item):
    """A new id, key and revision (a new link), keeping what was chosen and the day's count of uploads."""
    n = new()
    item.update({k: n[k] for k in ("id", "key", "rev", "file", "state", "pub", "when")})
    return item
