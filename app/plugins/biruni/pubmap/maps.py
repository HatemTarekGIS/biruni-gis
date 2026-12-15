"""The maps published from this PC: for each project, the map's id, its key (encrypted for this Windows user), the
last revision and its file in Google Drive - so a new version of the map keeps the same link."""
import json
import os

from qgis.core import QgsProject, QgsSettings

from ..secure import crypto
from . import pack

SETTING = "biruni/pubmap/maps"
MAX_MAPS = 200
MORE = {"file": "", "state": "", "pubs": [], "pub": "", "when": 0}     # Drive file id; live | paused | ""; times of the last
#                                               day's uploads; the signer; the last upload


def _all():
    try:
        d = json.loads(QgsSettings().value(SETTING, "") or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _slot(project):
    p = (project or QgsProject.instance()).fileName()
    return os.path.normcase(os.path.abspath(p)) if p else ""


def new():
    return {"id": pack.new_id(), "key": crypto.random_key(), "rev": 0, "fields": {}, "title": "", "by": "", **MORE, "pubs": []}


def load(project=None):
    """The map of this project. -> dict(id, key: bytes, rev, fields, title, by); a new one when there is none."""
    from ..field_photos.tunnel import unprotect

    d = _all().get(_slot(project))
    try:
        key = crypto.unb64(unprotect(d["key"]))
        if len(key) != 32:                # another Windows user: the key cannot be read here
            return new()
        m = new()
        m.update({k: d[k] for k in ("id", "rev", "fields", "title", "by")}, key=key)
        m.update({k: d[k] for k, v in MORE.items() if isinstance(d.get(k), type(v)) or k == "when" and k in d})
        return m
    except (TypeError, KeyError, ValueError):
        return new()


def save(m, project=None):
    """Keep the map of a saved project (one that was never saved has no name to keep it under). -> kept?"""
    from ..field_photos.tunnel import protect

    slot, key = _slot(project), protect(crypto.b64(m["key"]))
    if not slot or not key:
        return False
    d = _all()
    d.pop(slot, None)                     # the newest last
    d[slot] = {"id": m["id"], "key": key, "rev": m["rev"], "fields": m["fields"], "title": m["title"], "by": m["by"],
               **{k: m.get(k, v) for k, v in MORE.items()}}
    for old in list(d)[:-MAX_MAPS]:
        del d[old]
    QgsSettings().setValue(SETTING, json.dumps(d, ensure_ascii=False))
    return True
