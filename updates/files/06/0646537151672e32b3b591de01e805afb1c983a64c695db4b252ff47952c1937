"""The office template library: built-in templates plus the schemas saved in the settings folder (no widgets).

A library file is the schema itself plus an optional top-level `meta` key ({desc, icon, cat, tags, base, updated,
note}). `capture.clean_schema` drops `meta`, so job snapshots and the phone payload stay lean and an older Biruni
imports the file unchanged. Every saved revision is also kept in `.history/<id>/<rev>.json` (the newest 20)."""
import copy
import json
import os
import re
import time

from ..i18n import tr
from . import capture
from .capture import (MAX_DEPTH, MAX_NODES, MAX_SCHEMA_BYTES, NODE_ID_RE, SCHEMA_REF_RE, clean_schema, missing,
                      schema_features, schema_summary)
from .capture_templates import builtin_templates

HISTORY_KEEP = 20
HISTORY_DIR = ".history"
IMPORT_MAX_BYTES = 256_000
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
META_KEYS = ("desc", "icon", "cat", "tags", "base", "updated", "note")


# ---- the folder ---------------------------------------------------------------------------------------------------

def library_folder(settings_dir=None):
    from qgis.core import QgsApplication

    base = settings_dir or QgsApplication.qgisSettingsDirPath()
    return os.path.join(base, "biruni", "capture_schemas")


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = path + ".part"
    with open(part, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(part, path)


def _read(path):
    """(clean schema, clean meta) of a library or history file; raises OSError / ValueError when unreadable."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        raise ValueError("schema must be an object")
    return clean_schema(raw), clean_meta(raw.get("meta"))


def clean_meta(raw):
    """Gallery data of a template; only valid keys survive ({} when nothing is left)."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    desc = str(raw.get("desc") or "").strip()[:200]
    if desc:
        out["desc"] = desc
    for key in ("icon", "cat"):
        v = str(raw.get(key) or "").strip().lower()
        if SLUG_RE.match(v):
            out[key] = v
    tags = []
    for t in raw.get("tags") if isinstance(raw.get("tags"), (list, tuple)) else ():
        t = str(t).strip()[:24]
        if t and t not in tags:
            tags.append(t)
    if tags:
        out["tags"] = tags[:8]
    base = str(raw.get("base") or "").strip()
    if NODE_ID_RE.fullmatch(base) or SCHEMA_REF_RE.fullmatch(base):
        out["base"] = base
    upd = raw.get("updated")
    if isinstance(upd, int) and not isinstance(upd, bool) and upd > 0:
        out["updated"] = upd
    note = str(raw.get("note") or "").strip()[:300]
    if note:
        out["note"] = note
    return out


def _file(folder, sid):
    return os.path.join(folder, f"{sid}.json")


def _builtin_map():
    return {t["id"]: t for t in builtin_templates()}


def _library_files(settings_dir=None):
    """{id: (schema, meta, path)} for every readable library file (unreadable ones are skipped)."""
    folder = library_folder(settings_dir)
    out = {}
    if os.path.isdir(folder):
        for name in sorted(os.listdir(folder)):
            if not name.endswith(".json"):
                continue
            path = os.path.join(folder, name)
            try:
                s, m = _read(path)
            except (OSError, ValueError):
                continue
            out[s["id"]] = (s, m, path)
    return out


def load_office_schemas(settings_dir=None):
    """Return all schemas saved in the office library, or built-in templates merged with office overrides."""
    by_id = _builtin_map()
    for sid, (s, _m, _p) in _library_files(settings_dir).items():
        by_id[sid] = s
    return list(by_id.values())


# ---- saving, history ----------------------------------------------------------------------------------------------

def _history_path(folder, sid, rev):
    if not NODE_ID_RE.fullmatch(str(sid)):
        raise ValueError("bad template id")
    return os.path.join(folder, HISTORY_DIR, sid, f"{int(rev)}.json")


def _prune_history(folder, sid):
    d = os.path.join(folder, HISTORY_DIR, sid)
    revs = sorted((int(n[:-5]) for n in os.listdir(d) if n.endswith(".json") and n[:-5].isdigit()), reverse=True)
    for rev in revs[HISTORY_KEEP:]:
        try:
            os.remove(os.path.join(d, f"{rev}.json"))
        except OSError:
            pass


def _stored(s, meta):
    d = dict(s)
    if meta:
        d["meta"] = meta
    return d


def save_office_schema(schema, settings_dir=None, meta=None):
    """Validate and save a schema into `<qgisSettingsDir>/biruni/capture_schemas/<id>.json`.

    The revision goes up when the content changed: past the saved file's revision, and for the first override of a
    built-in id past the built-in's. `meta` (gallery data) is kept beside the schema; None keeps the existing one.
    Every saved revision is also written to `.history/<id>/<rev>.json`."""
    if isinstance(schema, dict) and "meta" in schema:
        meta = clean_meta(schema["meta"]) if meta is None else meta
    s = clean_schema(schema)
    folder = library_folder(settings_dir)
    os.makedirs(folder, exist_ok=True)
    path = _file(folder, s["id"])
    old_meta = {}
    if os.path.isfile(path):
        try:
            old, old_meta = _read(path)
            if old != s and s["rev"] <= old["rev"]:
                s = dict(s, rev=old["rev"] + 1)
        except (OSError, ValueError):
            pass
    else:
        b = _builtin_map().get(s["id"])
        if b is not None and b != s and s["rev"] <= b["rev"]:
            s = dict(s, rev=b["rev"] + 1)
    m = clean_meta(meta) if meta is not None else dict(old_meta)
    if m:
        m["updated"] = int(time.time() * 1000)
    body = _stored(s, m)
    _write_json(path, body)
    hp = _history_path(folder, s["id"], s["rev"])
    _write_json(hp, body)
    _prune_history(folder, s["id"])
    return s


def history(sid, settings_dir=None):
    """Saved revisions of a template, newest first: [{rev, title, updated, note, path, current}]."""
    if not NODE_ID_RE.fullmatch(str(sid)):
        return []
    folder = library_folder(settings_dir)
    d = os.path.join(folder, HISTORY_DIR, sid)
    out = []
    cur = _library_files(settings_dir).get(sid)
    if os.path.isdir(d):
        for name in os.listdir(d):
            if not (name.endswith(".json") and name[:-5].isdigit()):
                continue
            path = os.path.join(d, name)
            try:
                s, m = _read(path)
            except (OSError, ValueError):
                continue
            out.append({"rev": s["rev"], "title": s["title"], "updated": m.get("updated") or int(os.path.getmtime(path) * 1000),
                        "note": m.get("note", ""), "path": path, "current": bool(cur and cur[0]["rev"] == s["rev"])})
    out.sort(key=lambda e: -e["rev"])
    return out


def history_schema(sid, rev, settings_dir=None):
    """(schema, meta) of one saved revision; raises KeyError when there is none."""
    path = _history_path(library_folder(settings_dir), sid, rev)
    try:
        return _read(path)
    except (OSError, ValueError):
        raise KeyError(f"{sid}@{rev}") from None


def restore(sid, rev, settings_dir=None):
    """Make an old revision the newest one (the revision number keeps going up); returns the saved schema."""
    s, m = history_schema(sid, rev, settings_dir)
    cur = _library_files(settings_dir).get(sid)
    top = max([e["rev"] for e in history(sid, settings_dir)] + [cur[0]["rev"] if cur else 0, _builtin_map().get(sid, {}).get("rev", 0)])
    m = dict(m, note=tr("Restored from version {n}").format(n=rev))
    return save_office_schema(dict(s, rev=top + 1), settings_dir, meta=m)


# ---- entries ------------------------------------------------------------------------------------------------------

def _catalog_meta(sid):
    """Default gallery data of a built-in from capture_catalog (written by another workstream); {} until it exists."""
    try:
        from . import capture_catalog

        cat = capture_catalog.catalog() or {}
        if isinstance(cat, (list, tuple)):
            cat = {c.get("id"): c for c in cat if isinstance(c, dict)}
        return clean_meta(cat.get(sid))
    except Exception:  # noqa: BLE001 - the catalogue is optional
        return {}


def entries(settings_dir=None):
    """Everything the gallery shows: built-ins in order, then office templates by title.

    Each entry: {id, rev, title, schema, meta, source, builtin, path, summary, features, updated}, where source is
    'builtin' (as shipped), 'modified' (an office version of a built-in id) or 'custom'."""
    built = _builtin_map()
    files = _library_files(settings_dir)
    out = []
    for sid, b in built.items():
        f = files.get(sid)
        s, m, path = f if f else (b, {}, "")
        meta = dict(_catalog_meta(sid), **m)
        out.append(_entry(s, meta, "modified" if f else "builtin", path))
    custom = [(s, m, p) for sid, (s, m, p) in files.items() if sid not in built]
    custom.sort(key=lambda e: (e[0]["title"].lower(), e[0]["id"]))
    for s, m, p in custom:
        out.append(_entry(s, m, "custom", p))
    return out


def _entry(s, meta, source, path):
    upd = meta.get("updated") or (int(os.path.getmtime(path) * 1000) if path and os.path.isfile(path) else 0)
    return {"id": s["id"], "rev": s["rev"], "title": s["title"], "schema": s, "meta": meta, "source": source,
            "builtin": source == "builtin", "path": path, "summary": schema_summary(s),
            "features": schema_features(s), "updated": upd}


def entry(sid, settings_dir=None):
    return next((e for e in entries(settings_dir) if e["id"] == sid), None)


def unique_id(base, taken):
    """A valid, unused template id derived from `base` (`name_copy`, `name_copy2`, ...)."""
    stem = re.sub(r"[^a-z0-9_]+", "_", str(base or "").lower()).strip("_") or "template"
    if not stem[0].isalpha():
        stem = "t_" + stem
    stem = stem[:19].rstrip("_")
    cand, i = (stem if stem not in taken else f"{stem}_copy"), 2
    while cand in taken or not NODE_ID_RE.fullmatch(cand):
        cand = f"{stem}_copy{i}"[:24]
        i += 1
    return cand


def _taken_ids(settings_dir):
    return set(_builtin_map()) | set(_library_files(settings_dir))


def duplicate(sid, title=None, settings_dir=None):
    """Copy a template (built-in or office) to a new office template with a unique id; returns its entry."""
    src = entry(sid, settings_dir)
    if src is None:
        raise KeyError(sid)
    new_id = unique_id(sid + "_copy", _taken_ids(settings_dir))
    s = copy.deepcopy(src["schema"])
    s["id"], s["rev"] = new_id, 1
    s["title"] = (title or tr("{title} (copy)").format(title=s["title"]))[:80]
    meta = dict(src["meta"])
    meta["base"] = src["meta"].get("base") or f"{sid}@{src['rev']}"
    meta.pop("note", None)
    save_office_schema(s, settings_dir, meta=meta)
    return entry(new_id, settings_dir)


def delete(sid, settings_dir=None):
    """Remove an office template (for a built-in id: its office version, back to the shipped one).

    Jobs keep their own frozen copy and the history stays, so the template can be restored. True when removed."""
    path = _file(library_folder(settings_dir), sid)
    if not NODE_ID_RE.fullmatch(str(sid)) or not os.path.isfile(path):
        return False
    os.remove(path)
    return True


# ---- import and export --------------------------------------------------------------------------------------------

def export_template(sid_or_schema, path, settings_dir=None, with_meta=True):
    """Write a template as a JSON file that `clean_schema` (and an older Biruni) imports as it is; returns path."""
    if isinstance(sid_or_schema, dict):
        s, meta = clean_schema(sid_or_schema), clean_meta(sid_or_schema.get("meta"))
    else:
        e = entry(sid_or_schema, settings_dir)
        if e is None:
            raise KeyError(sid_or_schema)
        s, meta = e["schema"], e["meta"]
    _write_json(path, _stored(s, meta if with_meta else {}))
    return path


def import_template(path_or_obj, settings_dir=None, on_conflict="rename"):
    """Add a template file (or already loaded dict) to the library; returns its entry.

    `on_conflict`: 'rename' gives a taken id a new one (the copy's `base` points at the original), 'replace'
    saves it as the next revision of that id. Raises ValueError for a file that is not a valid template."""
    if isinstance(path_or_obj, dict):
        raw = path_or_obj
    else:
        try:
            if os.path.getsize(path_or_obj) > IMPORT_MAX_BYTES:
                raise ValueError("file too large")
            with open(path_or_obj, encoding="utf-8-sig") as f:
                raw = json.load(f)
        except OSError as e:
            raise ValueError(str(e)) from e
    s = clean_schema(raw)
    meta = clean_meta(raw.get("meta"))
    meta.pop("updated", None)
    taken = _taken_ids(settings_dir)
    if s["id"] in taken:
        cur = entry(s["id"], settings_dir)
        if cur is not None and cur["schema"] == s:
            return cur
        if on_conflict == "replace":
            s = dict(s, rev=max(s["rev"], cur["rev"] + 1))
        else:
            meta["base"] = meta.get("base") or f"{s['id']}@{s['rev']}"
            s = dict(s, id=unique_id(s["id"] + "_copy", taken), rev=1)
    saved = save_office_schema(s, settings_dir, meta=meta)
    return entry(saved["id"], settings_dir)


# ---- comparing and checking ---------------------------------------------------------------------------------------

_NODE_FIELDS = ("label", "req", "repeat", "photos", "gps", "hint", "shot", "if")


def _flatten(s):
    nodes, qs = {}, {}

    def add_q(scope, lst):
        for i, q in enumerate(lst or ()):
            qs[(scope, q["name"])] = dict(q, _pos=i)

    def walk(lst, parent):
        for i, n in enumerate(lst or ()):
            nodes[n["id"]] = dict({k: n.get(k) for k in _NODE_FIELDS}, _parent=parent, _pos=i)
            add_q(n["id"], n.get("q"))
            walk(n.get("nodes"), n["id"])

    add_q("", s.get("job"))
    walk(s.get("nodes"), "")
    return nodes, qs


def diff(a, b):
    """What changed from template `a` to template `b`: a list of {kind, what, id, field, old, new}.

    kind is added / removed / changed / moved; what is setting / node / question; for a question `id` is
    'node.question' (the node is '' for job-header questions)."""
    a, b = clean_schema(a), clean_schema(b)
    out = []
    for f in ("title", "gps", "ui"):
        if a.get(f) != b.get(f):
            out.append({"kind": "changed", "what": "setting", "id": f, "field": f, "old": a.get(f), "new": b.get(f)})
    na, qa = _flatten(a)
    nb, qb = _flatten(b)
    for nid in nb:
        if nid not in na:
            out.append({"kind": "added", "what": "node", "id": nid, "field": "", "old": None, "new": nb[nid]["label"]})
    for nid in na:
        if nid not in nb:
            out.append({"kind": "removed", "what": "node", "id": nid, "field": "", "old": na[nid]["label"], "new": None})
        else:
            for f in _NODE_FIELDS:
                if na[nid][f] != nb[nid][f]:
                    out.append({"kind": "changed", "what": "node", "id": nid, "field": f, "old": na[nid][f], "new": nb[nid][f]})
            if na[nid]["_parent"] != nb[nid]["_parent"] or na[nid]["_pos"] != nb[nid]["_pos"]:
                out.append({"kind": "moved", "what": "node", "id": nid, "field": "",
                            "old": [na[nid]["_parent"], na[nid]["_pos"]], "new": [nb[nid]["_parent"], nb[nid]["_pos"]]})
    for key in qb:
        if key not in qa:
            out.append({"kind": "added", "what": "question", "id": ".".join(key), "field": "", "old": None, "new": qb[key]["label"]})
    for key in qa:
        qid = ".".join(key)
        if key not in qb:
            out.append({"kind": "removed", "what": "question", "id": qid, "field": "", "old": qa[key]["label"], "new": None})
            continue
        for f in sorted((set(qa[key]) | set(qb[key])) - {"_pos", "name"}):
            if qa[key].get(f) != qb[key].get(f):
                out.append({"kind": "changed", "what": "question", "id": qid, "field": f,
                            "old": qa[key].get(f), "new": qb[key].get(f)})
        if qa[key]["_pos"] != qb[key]["_pos"]:
            out.append({"kind": "moved", "what": "question", "id": qid, "field": "",
                        "old": qa[key]["_pos"], "new": qb[key]["_pos"]})
    return out


def _lint_item(level, code, where, msg):
    return {"level": level, "code": code, "where": where, "msg": msg}


def lint(schema):
    """Plain-language problems of a template, as [{level, code, where, msg}] (level: error / warn).

    Codes: invalid, repeat_untitled, choice_few, dup_label, photo_min0, empty_job, dangling_cond, near_limit.
    Works on a raw or a cleaned schema; `where` is a node id, 'node.question', or ''."""
    out = []
    raw = schema if isinstance(schema, dict) else {}
    try:
        s = clean_schema(raw)
    except ValueError as e:
        return [_lint_item("error", "invalid", "", tr("The template is not valid: {e}").format(e=e))]

    def check_cond(cond, scope, where, label):
        for c in (cond or {}).get("c") or () if isinstance(cond, dict) else ():
            if not isinstance(c, dict):
                continue
            if c.get("q") not in scope:
                out.append(_lint_item("warn", "dangling_cond", where,
                                      tr("The condition on «{label}» points at a question that is not available there").format(label=label)))
                continue
            q = scope[c.get("q")]
            if c.get("op") not in ("eq", "ne", "in") or q.get("type") not in ("choice", "multi") or q.get("other"):
                continue
            have = [str(x).strip() for x in q.get("choices") or ()]
            v = c.get("v")
            if have and any(str(x) not in have for x in (v if isinstance(v, list) else [v])):
                out.append(_lint_item("warn", "cond_value", where,
                                      tr("The condition on «{label}» waits for a value that is not one of the choices").format(label=label)))

    def dup_labels(items, where, what):
        seen = set()
        for it in items:
            key = it["label"].strip().lower()
            if key in seen:
                out.append(_lint_item("warn", "dup_label", where,
                                      tr("Two {what} are named «{label}»").format(what=what, label=it["label"])))
            seen.add(key)

    def walk(raw_nodes, clean_nodes, scope, parent_id):
        raw_nodes = raw_nodes if isinstance(raw_nodes, (list, tuple)) else []
        by_id = {n.get("id"): n for n in raw_nodes if isinstance(n, dict)}
        dup_labels(clean_nodes, parent_id, tr("items"))
        for n in clean_nodes:
            rn = by_id.get(n["id"], {})
            qs = n.get("q") or []
            if n.get("repeat") and not any(q.get("title") for q in qs):
                out.append(_lint_item("warn", "repeat_untitled", n["id"],
                                      tr("The group «{label}» has no question that names its items").format(label=n["label"])))
            ph = n.get("photos")
            if n.get("req", True) and ph and ph[0] == 0 and ph[1] > 0:
                out.append(_lint_item("warn", "photo_min0", n["id"],
                                      tr("«{label}» is required but its photo minimum is 0").format(label=n["label"])))
            dup_labels(qs, n["id"], tr("questions"))
            for q in qs:
                if q["type"] in ("choice", "multi") and len(q.get("choices") or ()) < 2:
                    out.append(_lint_item("warn", "choice_few", f"{n['id']}.{q['name']}",
                                          tr("The question «{label}» has fewer than two choices").format(label=q["label"])))
            # conditions are judged on the raw input: the cleaner already drops the dangling ones
            rq = {q.get("name") or q.get("label"): q for q in (rn.get("q") or ()) if isinstance(q, dict)}
            earlier = dict(scope)
            for q in rn.get("q") or ():
                if isinstance(q, dict):
                    check_cond(q.get("if"), earlier, f"{n['id']}.{q.get('name') or ''}", str(q.get("label") or ""))
                    earlier[q.get("name") or q.get("label")] = q
            check_cond(rn.get("if"), scope, n["id"], n["label"])
            names = dict(scope, **{str(k): q for k, q in rq.items()})
            walk(rn.get("nodes"), n.get("nodes") or [], names, n["id"])

    dup_labels(s.get("job") or [], "", tr("questions"))
    for q in s.get("job") or []:
        if q["type"] in ("choice", "multi") and len(q.get("choices") or ()) < 2:
            out.append(_lint_item("warn", "choice_few", f".{q['name']}",
                                  tr("The question «{label}» has fewer than two choices").format(label=q["label"])))
    earlier = {}
    for q in raw.get("job") or ():
        if isinstance(q, dict):
            check_cond(q.get("if"), earlier, f".{q.get('name') or ''}", str(q.get("label") or ""))
            earlier[q.get("name") or q.get("label")] = q
    walk(raw.get("nodes"), s["nodes"], {}, "")
    if not missing(s, None, ()):
        out.append(_lint_item("warn", "empty_job", "", tr("This template can be finished without doing anything")))
    size = schema_summary(s)["bytes"]
    sm = schema_summary(s)
    if size > MAX_SCHEMA_BYTES * 0.9 or sm["nodes"] > MAX_NODES * 0.9 or sm["depth"] >= MAX_DEPTH:
        out.append(_lint_item("warn", "near_limit", "",
                              tr("The template is near a size limit ({kb} of {max_kb} KB, {nodes} of {max_nodes} items, "
                                 "{depth} of {max_depth} levels)").format(
                                  kb=round(size / 1000), max_kb=MAX_SCHEMA_BYTES // 1000, nodes=sm["nodes"],
                                  max_nodes=MAX_NODES, depth=sm["depth"], max_depth=MAX_DEPTH)))
    return out


# ---- phone capability ---------------------------------------------------------------------------------------------

def phone_features():
    """The features the phone page declares (server.CAP_FEATURES); an empty tuple until the page declares any."""
    try:
        from . import server

        return tuple(str(x) for x in getattr(server, "CAP_FEATURES", ()) or ())
    except Exception:  # noqa: BLE001 - never let the capability check break the editor
        return ()
