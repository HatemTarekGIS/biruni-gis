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


def _entry_id(project):
    """The map's id as the project file itself states it: it travels with a moved or renamed project."""
    return (project or QgsProject.instance()).readEntry("Biruni", "/pubmap", "")[0]


def _moved_from(records, mid):
    """The path under which the map with this id was kept and which is gone now; "" otherwise. A copy made with
    "Save As" while the original still exists does not take over the original's public link."""
    return next((s for s, d in records.items()
                 if mid and isinstance(d, dict) and d.get("id") == mid and not os.path.exists(s)), "")


def load(project=None):
    """The map of this project. -> dict(id, key: bytes, rev, fields, title, by); a new one when there is none."""
    from ..field_photos.tunnel import unprotect

    records, slot = _all(), _slot(project)
    d = records.get(slot)
    was = "" if d or not slot else _moved_from(records, _entry_id(project))
    if was:           # moved or renamed: kept under the new name at once, so a later copy is seen to be a copy
        d = records[slot] = records.pop(was)
        QgsSettings().setValue(SETTING, json.dumps(records, ensure_ascii=False))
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
    d.pop(_moved_from(d, m["id"]), None)  # the project was moved or renamed: one record, under its new name
    d.pop(slot, None)                     # the newest last
    d[slot] = {"id": m["id"], "key": key, "rev": m["rev"], "fields": m["fields"], "title": m["title"], "by": m["by"],
               **{k: m.get(k, v) for k, v in MORE.items()}}
    for old in list(d)[:-MAX_MAPS]:
        del d[old]
    QgsSettings().setValue(SETTING, json.dumps(d, ensure_ascii=False))
    if _entry_id(project) != m["id"]:
        (project or QgsProject.instance()).writeEntry("Biruni", "/pubmap", m["id"])
    return True
