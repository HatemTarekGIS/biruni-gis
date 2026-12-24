"""Capture schema model: dynamic trees of what the field surveyor photographs and answers (no Qt)."""
import datetime as dt
import hashlib
import json
import re
import secrets
import time
import unicodedata

MAX_SCHEMA_BYTES = 48_000
MAX_NODES = 200
MAX_DEPTH = 6
MAX_PHOTOS = 50
MAX_REPEAT = 200
MAX_CAP = 60_000
MIN_SKIP_LEN = 3

NODE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}$")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{4,32}$")
IID_RE = re.compile(r"^[a-z0-9]{4,16}$")
DEV_RE = re.compile(r"^[A-Za-z0-9_-]{2,64}$")
SCHEMA_REF_RE = re.compile(r"^[a-z][a-z0-9_]{0,23}@\d+$")

FIELD_TYPES = ("text", "number", "integer", "choice", "multi", "yesno", "date", "barcode", "time", "longtext", "info")
NEW_TYPES = ("time", "longtext", "info")  # Tier B: an older phone page or PC shows these as plain text
COND_OPS = ("eq", "ne", "in", "gt", "ge", "lt", "le", "set", "unset")
MAX_COND = 3
MAX_IN_VALUES = 20
TEXT_PATTERNS = {  # presets, not free regex: the phone and the PC must agree
    "digits": r"^\d+$",
    "phone_eg": r"^(?:\+20|0020|0)?1[0125]\d{8}$",
    "phone_sa": r"^(?:\+966|00966|0)?5\d{8}$",
    "nid_eg": r"^[23]\d{13}$",
    "nid_sa": r"^[12]\d{9}$",
    "email": r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    "plate": r"^[\w\- ]{3,12}$",
}
TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
MAX_TEAM = 12
GPS_AVG_MODES = ("off", "opt", "auto", "req")
MAX_FIELDS, MAX_CHOICES = 30, 50
RESERVED = {"fid", "geom", "geometry", "photo_id", "photo", "taken", "kind", "note", "accuracy_m", "altitude",
            "compass", "heading", "fix_age_s", "device", "avg_n", "avg_sd_m", "avg_best_m", "avg_dur_s", "level_id", "unit_id",
            "surveyor", "device_id", "job_id", "job_item",
            "gnss_class", "gnss_sats", "gnss_l5", "gnss_cn0", "gnss_hdop", "acc68_m", "acc95_m", "gnss_flags",
            "pos_source", "est_radius_m", "est_state", "est_anchors",
            "az_mag", "az_decl", "az_true", "az_method", "az_tilt", "az_acc", "az_lag", "pq", "pq_sharp"}
NAME_RE = re.compile(r"^[^\W\d]\w{0,29}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CTRL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")  # + bidi marks


def _num(v, lo=None, hi=None):
    if v is None or isinstance(v, bool):
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if v != v or (lo is not None and v < lo) or (hi is not None and v > hi):
        return None
    return v


def _int(v, lo=None, hi=None):
    v = _num(v, lo, hi)
    return int(v) if v is not None and v == int(v) else None


# half of an emoji (a phone cut the text there): no file can hold it, and it would stop the whole job from being kept
_HALF_RE = re.compile("[\ud800-\udfff]")


def _text(v, n):
    return _HALF_RE.sub("", str(v)).strip()[:n] if v not in (None, "") else ""


def _barcode(v):
    if v in (None, ""):
        return ""
    return CTRL_RE.sub(" ", _HALF_RE.sub("", str(v))).strip()[:250]


def clean_shot(raw):
    """Photo guidance {dir: [bearing, tolerance], orient: l|p}; None when empty or invalid."""
    if not isinstance(raw, dict):
        return None
    out = {}
    d = raw.get("dir")
    if isinstance(d, (list, tuple)) and len(d) == 2:
        b, tol = _num(d[0], 0, 360), _num(d[1], 1, 180)
        if b is not None and tol is not None:
            out["dir"] = [round(b % 360, 1) if b != int(b) else int(b) % 360, round(tol, 1) if tol != int(tol) else int(tol)]
    if raw.get("orient") in ("l", "p"):
        out["orient"] = raw["orient"]
    return out or None


def clean_gps(raw):
    """Validate and normalize an optional gps config object; returns None when empty or invalid."""
    if not isinstance(raw, dict):
        return None
    out = {}
    avg = raw.get("avg")
    if isinstance(avg, str) and avg in GPS_AVG_MODES:
        out["avg"] = avg
    n = _int(raw.get("n"), 3, 60)
    if n is not None:
        out["n"] = n
    t = _int(raw.get("t"), 5, 120)
    if t is not None:
        out["t"] = t
    sd = _num(raw.get("sd"), 0, 1000)
    if sd is not None and sd > 0:
        out["sd"] = sd
    acc = _num(raw.get("acc"), 0, 10000)
    if acc is not None and acc > 0:
        out["acc"] = acc
    return out or None


def _column_name(label, taken):
    label = "".join(c for c in label if unicodedata.category(c) != "Mn")
    n = re.sub(r"\W+", "_", label.strip().lower()).strip("_")[:30] or "field"
    if not NAME_RE.match(n):
        n = ("f_" + n)[:30]
    base, i = n, 2
    while n in taken or n in RESERVED:
        n = f"{base[:26]}_{i}"
        i += 1
    return n


def _scalar(v):
    """A condition operand: bool, number or short text; None when it is none of these."""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        n = _num(v)
        if n is None:
            return None
        return int(n) if n == int(n) else n
    t = _text(v, 60) if isinstance(v, str) else ""
    return t or None


def clean_cond(raw, known=None):
    """Validate a visibility condition {mode: all/any, c: [{q, op, v}]} (up to 3 clauses).

    `known` is the set of question names a clause may refer to (None: any valid name).
    Returns None when nothing valid is left, so the item is simply always shown."""
    if not isinstance(raw, dict) or not isinstance(raw.get("c"), (list, tuple)):
        return None
    out = []
    for c in raw["c"]:
        if not isinstance(c, dict):
            continue
        q, op = _text(c.get("q"), 30), c.get("op")
        if not NAME_RE.match(q) or (known is not None and q not in known) or op not in COND_OPS:
            continue
        d = {"q": q, "op": op}
        if op == "in":
            vals = []
            for x in c.get("v") if isinstance(c.get("v"), (list, tuple)) else ():
                x = _scalar(x)
                if x is not None and x not in vals:
                    vals.append(x)
            if not vals:
                continue
            d["v"] = vals[:MAX_IN_VALUES]
        elif op in ("gt", "ge", "lt", "le"):
            v = _scalar(c.get("v"))
            if v is None or isinstance(v, bool):
                continue
            d["v"] = v
        elif op in ("eq", "ne"):
            v = _scalar(c.get("v"))
            if v is None:
                continue
            d["v"] = v
        out.append(d)
        if len(out) == MAX_COND:
            break
    if not out:
        return None
    return {"mode": "any" if raw.get("mode") == "any" else "all", "c": out}


def _items(a):
    """The chosen items of a multi answer ('a; b' or a list); a single value gives itself."""
    if isinstance(a, (list, tuple)):
        return [str(x).strip() for x in a]
    if isinstance(a, str) and ";" in a:
        return [x.strip() for x in a.split(";") if x.strip()]
    return None


def _same(a, v):
    if isinstance(a, (list, tuple)):
        return any(_same(x, v) for x in a)
    if isinstance(a, bool) or isinstance(v, bool):
        return isinstance(a, bool) and isinstance(v, bool) and a == v
    if isinstance(a, (int, float)) and isinstance(v, (int, float)):
        return float(a) == float(v)
    if isinstance(a, str) and isinstance(v, str):
        return a == v or v in (_items(a) or ())
    if isinstance(a, (int, float)) and isinstance(v, str):
        n = _num(v)
        return n is not None and n == float(a)
    return False


def _order(a, v):
    """-1/0/1 for numbers (or same-format date/time text); None when they cannot be compared."""
    if isinstance(a, bool) or isinstance(v, bool):
        return None
    if isinstance(a, (int, float)) and isinstance(v, (int, float)):
        return (a > v) - (a < v)
    if isinstance(a, str) and isinstance(v, str) and (DATE_RE.match(a) and DATE_RE.match(v)
                                                       or TIME_RE.match(a) and TIME_RE.match(v)):
        return (a > v) - (a < v)
    if isinstance(a, str) and isinstance(v, (int, float)):
        n = _num(a)
        return None if n is None else (n > v) - (n < v)
    return None


def _clause_ok(c, a):
    op, v = c["op"], c.get("v")
    empty = a is None or a == "" or a == []
    if op == "set":
        return not empty
    if op == "unset":
        return empty
    if empty:
        return op == "ne"
    if op == "eq":
        return _same(a, v)
    if op == "ne":
        return not _same(a, v)
    if op == "in":
        return any(_same(a, x) for x in v) or any(_same(i, x) for i in (_items(a) or ()) for x in v)
    o = _order(a, v)
    if o is None:
        return False
    return {"gt": o > 0, "ge": o >= 0, "lt": o < 0, "le": o <= 0}[op]


def cond_ok(cond, lookup):
    """True when the item is shown. `lookup` is {question name: answer} or a function name -> answer (None: no answer).

    No condition (or an unusable one) means shown."""
    if not isinstance(cond, dict) or not cond.get("c"):
        return True
    get = lookup if callable(lookup) else (lambda n: (lookup or {}).get(n))
    res = [_clause_ok(c, get(c["q"])) for c in cond["c"]]
    return any(res) if cond.get("mode") == "any" else all(res)


def _clean_default(d, raw):
    """The `def` of a question, cleaned like an answer; absent when it does not fit the type."""
    t = d["type"]
    if t == "info" or raw in (None, ""):
        return None
    checked = clean_values([d], {d["name"]: raw}).get(d["name"])
    if checked is None:
        return None
    if t == "choice" and checked not in d["choices"]:
        return None
    if t == "multi":
        parts = [x for x in (_items(checked) or [checked]) if x in d["choices"]]
        checked = "; ".join(parts)
        return checked or None
    return checked


def clean_questions(form, keep=False, title=True, scope=()):
    """Questions for a job or node: server.clean_form rules, plus optional title flag.

    Tier A/B keys (all optional): hint, unit, dec, def, if, len, pat, other. `scope` holds the names of
    questions in ancestor nodes that an `if` clause may also refer to."""
    out, taken = [], set()
    for f in form if isinstance(form, (list, tuple)) else ():
        if not isinstance(f, dict) or not _text(f.get("label"), 60):
            continue
        t = f.get("type") if f.get("type") in FIELD_TYPES else "text"
        name = _text(f.get("name"), 30)
        if not NAME_RE.match(name) or name in taken or name in RESERVED:
            name = _column_name(_text(f.get("label"), 60), taken)
        taken.add(name)
        d = {"name": name, "label": _text(f.get("label"), 60), "type": t,
             "req": bool(f.get("req")) and t != "info", "keep": bool(f.get("keep")) if keep else False}
        if t in ("choice", "multi"):
            choices = []
            for c in f.get("choices") or ():
                c = _text(c, 60)
                if c and c not in choices:
                    choices.append(c)
            if not choices:
                continue
            d["choices"] = choices[:MAX_CHOICES]
        elif t in ("number", "integer"):
            lo, hi = _num(f.get("min")), _num(f.get("max"))
            if lo is not None and hi is not None and lo > hi:
                lo, hi = hi, lo
            d["min"], d["max"] = lo, hi
        if title and f.get("title") and t != "info":
            d["title"] = True
        # ---- Tier A/B extras: each is written only when present, so an old question comes out unchanged ----
        hint = _text(f.get("hint"), 120) if isinstance(f.get("hint"), str) else ""
        if hint:
            d["hint"] = hint
        if t in ("number", "integer"):
            unit = _text(f.get("unit"), 12) if isinstance(f.get("unit"), str) else ""
            if unit:
                d["unit"] = unit
        if t == "number":
            dec = _int(f.get("dec"), 0, 6)
            if dec is not None:
                d["dec"] = dec
        if t in ("text", "longtext"):
            ln = f.get("len")
            if isinstance(ln, (list, tuple)) and len(ln) == 2:
                cap_n = 2000 if t == "longtext" else 250
                lmin, lmax = _int(ln[0], 0, cap_n), _int(ln[1], 0, cap_n)
                if lmin is not None and lmax is not None and lmin <= lmax and (lmin, lmax) != (0, cap_n):
                    d["len"] = [lmin, lmax]
        if t == "text" and f.get("pat") in TEXT_PATTERNS:
            d["pat"] = f.get("pat")
        if t == "choice" and f.get("other") is True:
            d["other"] = True
        if "def" in f:
            dv = _clean_default(d, f.get("def"))
            if dv is not None:
                d["def"] = dv
        if f.get("if") is not None:
            cond = clean_cond(f.get("if"), {x["name"] for x in out} | set(scope or ()))
            if cond:
                d["if"] = cond
        out.append(d)
        if len(out) == MAX_FIELDS:
            break
    return out


def clean_values(form, values):
    """Checked answers against a question list."""
    out = {}
    values = values if isinstance(values, dict) else {}
    for f in form or ():
        v, t = values.get(f["name"]), f["type"]
        if v is None or v == "" or v == []:
            continue
        if t == "info":
            continue
        if t == "text":
            v = _text(v, 250)
        elif t == "longtext":
            v = _text(v, 2000)
        elif t == "time":
            v = _text(v, 5)
            if not TIME_RE.match(v):
                continue
        elif t == "barcode":
            v = _barcode(v)
        elif t in ("number", "integer"):
            v = _num(v, f.get("min"), f.get("max"))
            if v is None or (t == "integer" and v != int(v)):
                continue
            v = int(v) if t == "integer" else v
        elif t == "choice":
            v = _text(v, 60)
        elif t == "multi":
            v = "; ".join(x for x in (_text(x, 60) for x in (v if isinstance(v, list) else [v])) if x)[:500]
        elif t == "yesno":
            if not isinstance(v, bool):
                continue
        elif t == "date":
            v = _text(v, 10)
            try:
                dt.date.fromisoformat(v)
            except ValueError:
                continue
            if not DATE_RE.match(v):
                continue
        if v != "":
            out[f["name"]] = v
    return out


def clean_schema(raw):
    """Validate and normalize a capture schema; raises ValueError on invalid input."""
    if not isinstance(raw, dict):
        raise ValueError("schema must be an object")
    raw_bytes = len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if raw_bytes > MAX_SCHEMA_BYTES:
        raise ValueError("schema exceeds 48 KB")
    sid = _text(raw.get("id"), 24)
    if not NODE_ID_RE.match(sid):
        raise ValueError(f"bad schema id: {sid!r}")
    rev = _int(raw.get("rev", 1), 1, 1_000_000)
    if rev is None:
        raise ValueError("bad rev")
    title = _text(raw.get("title"), 80)
    if not title:
        raise ValueError("missing schema title")
    job_q = clean_questions(raw.get("job") or (), keep=False, title=True)
    seen_ids = set()
    counts = [0]

    def clean_node(n, depth, scope=frozenset()):
        if depth > MAX_DEPTH:
            raise ValueError("schema depth exceeds 6")
        if not isinstance(n, dict):
            raise ValueError("node must be an object")
        counts[0] += 1
        if counts[0] > MAX_NODES:
            raise ValueError("schema has more than 200 nodes")
        nid = _text(n.get("id"), 24)
        if not NODE_ID_RE.match(nid):
            raise ValueError(f"bad node id: {nid!r}")
        if nid in seen_ids:
            raise ValueError(f"duplicate node id: {nid}")
        seen_ids.add(nid)
        label = _text(n.get("label"), 60)
        if not label:
            raise ValueError(f"missing label on node {nid}")
        req = True if n.get("req") is None else bool(n.get("req"))
        out = {"id": nid, "label": label, "req": req}
        if n.get("repeat") is not None:
            rep = n.get("repeat")
            if not isinstance(rep, dict):
                raise ValueError(f"bad repeat on {nid}")
            rmin = _int(rep.get("min", 0), 0, MAX_REPEAT)
            rmax = _int(rep.get("max", 1), 1, MAX_REPEAT)
            if rmin is None or rmax is None or rmin > rmax:
                raise ValueError(f"bad repeat range on {nid}")
            out["repeat"] = {"min": rmin, "max": rmax}
        if n.get("photos") is not None:
            ph = n.get("photos")
            if not isinstance(ph, (list, tuple)) or len(ph) != 2:
                raise ValueError(f"bad photos on {nid}")
            pmin = _int(ph[0], 0, MAX_PHOTOS)
            pmax = _int(ph[1], 0, MAX_PHOTOS)
            if pmin is None or pmax is None or pmin > pmax:
                raise ValueError(f"bad photos range on {nid}")
            out["photos"] = [pmin, pmax]
        qs = []
        if n.get("q"):
            qs = clean_questions(n.get("q"), keep=False, title=True, scope=scope)
            if qs:
                out["q"] = qs
        if n.get("gps") is not None:
            g = clean_gps(n.get("gps"))
            if g:
                out["gps"] = g
        # ---- Tier B node keys: written only when present ----
        hint = _text(n.get("hint"), 160) if isinstance(n.get("hint"), str) else ""
        if hint:
            out["hint"] = hint
        shot = clean_shot(n.get("shot"))
        if shot:
            out["shot"] = shot
        if n.get("if") is not None:
            cond = clean_cond(n.get("if"), scope)
            if cond:
                out["if"] = cond
        if n.get("nodes") is not None:
            ch = n.get("nodes")
            if not isinstance(ch, (list, tuple)):
                raise ValueError(f"bad child nodes on {nid}")
            child_scope = frozenset(scope) | {q["name"] for q in qs}
            cleaned_ch = [clean_node(c, depth + 1, child_scope) for c in ch]
            if cleaned_ch:
                out["nodes"] = cleaned_ch
        return out

    raw_nodes = raw.get("nodes")
    if not isinstance(raw_nodes, (list, tuple)) or not raw_nodes:
        raise ValueError("schema needs at least one node")
    nodes = [clean_node(n, 1) for n in raw_nodes]
    res = {"biruni_capture": 1, "id": sid, "rev": rev, "title": title, "job": job_q, "nodes": nodes}
    if raw.get("gps") is not None:
        g = clean_gps(raw.get("gps"))
        if g:
            res["gps"] = g
    ui = raw.get("ui")
    if isinstance(ui, dict) and ui.get("pages") is True:
        res["ui"] = {"pages": True}
    if len(json.dumps(res, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_SCHEMA_BYTES:
        raise ValueError("schema exceeds 48 KB")
    return res


def schema_key(schema):
    return f"{schema['id']}@{schema['rev']}"


def clean_cap(raw):
    """Clean photo metadata cap binding: {j, k, pl, ch} or None."""
    if not isinstance(raw, dict):
        return None
    raw_j = raw.get("j")
    if not isinstance(raw_j, str):
        return None
    j = raw_j.strip()
    if not j or not JOB_ID_RE.fullmatch(j):
        return None
    k = _text(raw.get("k"), 48)
    if not k:
        return None
    if k != "*":
        parts = k.split(":", 1)
        if len(parts) != 2 or not NODE_ID_RE.match(parts[1]):
            return None
        if parts[0] and not IID_RE.match(parts[0]):
            return None
    pl = _text(raw.get("pl"), 240)
    ch_out = []
    for entry in raw.get("ch") if isinstance(raw.get("ch"), (list, tuple)) else ():
        if not isinstance(entry, (list, tuple)) or len(entry) < 3:
            continue
        nid, iid, order = _text(entry[0], 24), _text(entry[1], 16), _int(entry[2], 1, MAX_REPEAT)
        if NODE_ID_RE.match(nid) and IID_RE.match(iid) and order is not None:
            ch_out.append([nid, iid, order])
            if len(ch_out) >= MAX_DEPTH:
                break
    return {"j": j, "k": k, "pl": pl, "ch": ch_out}


def _valid_slot_key(k):
    if not isinstance(k, str) or not k or len(k) > 48:
        return False
    if k == "*":
        return True
    parts = k.split(":", 1)
    if len(parts) != 2 or not NODE_ID_RE.match(parts[1]):
        return False
    return not parts[0] or bool(IID_RE.match(parts[0]))


def clean_state(raw, schema=None):
    """Validate and normalize a job state snapshot from a phone."""
    if not isinstance(raw, dict):
        raise ValueError("state must be an object")
    raw_job = raw.get("job")
    if not isinstance(raw_job, str):
        raise ValueError("bad job id")
    job = raw_job.strip()
    if not job or not JOB_ID_RE.fullmatch(job):
        raise ValueError("bad job id")
    raw_dev = raw.get("dev")
    if not isinstance(raw_dev, str):
        raise ValueError("bad dev id")
    dev = raw_dev.strip()
    if not dev or not DEV_RE.fullmatch(dev):
        raise ValueError("bad dev id")
    rev = _int(raw.get("rev", 0), 0, 1_000_000_000)
    if rev is None:
        raise ValueError("bad rev")
    t = _int(raw.get("t", 0), 0) or 0
    by = _text(raw.get("by"), 40)
    s_ref = _text(raw.get("s"), 40)
    if schema is not None and not s_ref:
        s_ref = schema_key(schema)

    node_map = {}
    if schema is not None:
        def _collect(nodes):
            for n in nodes:
                node_map[n["id"]] = n
                if n.get("nodes"):
                    _collect(n["nodes"])
        _collect(schema.get("nodes") or ())

    inst = {}
    raw_inst = raw.get("inst") if isinstance(raw.get("inst"), dict) else {}
    for iid, info in raw_inst.items():
        iid = _text(iid, 16)
        if not IID_RE.match(iid) or not isinstance(info, dict):
            continue
        nid = _text(info.get("n"), 24)
        if not NODE_ID_RE.match(nid):
            continue
        if node_map and (nid not in node_map or not node_map[nid].get("repeat")):
            continue
        p = _text(info.get("p"), 16)
        if p and not IID_RE.match(p):
            continue
        o = _int(info.get("o", 1), 1, MAX_REPEAT) or 1
        it_t = _int(info.get("t", 0), 0) or 0
        del_t = _int(info.get("del", 0), 0) or 0
        inst[iid] = {"n": nid, "p": p, "o": o, "t": it_t, "del": del_t}

    ans = {}
    raw_ans = raw.get("ans") if isinstance(raw.get("ans"), dict) else {}
    for k, qmap in raw_ans.items():
        if not _valid_slot_key(k) or not isinstance(qmap, dict):
            continue
        nid = k.split(":", 1)[1] if ":" in k else ""
        q_defs = {q["name"]: q for q in (node_map.get(nid, {}).get("q") or ())} if node_map else None
        cleaned_q = {}
        for qname, pair in qmap.items():
            qname = _text(qname, 30)
            if not qname:
                continue
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                val, vt = pair[0], _int(pair[1], 0) or 0
            else:
                val, vt = pair, t
            if q_defs is not None:
                if qname not in q_defs:
                    continue
                checked = clean_values([q_defs[qname]], {qname: val})
                if qname not in checked:
                    continue
                val = checked[qname]
            cleaned_q[qname] = [val, vt]
        if cleaned_q:
            ans[k] = cleaned_q

    note = {}
    raw_note = raw.get("note") if isinstance(raw.get("note"), dict) else {}
    for k, pair in raw_note.items():
        if not _valid_slot_key(k):
            continue
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            txt, nt = _text(pair[0], 500), _int(pair[1], 0) or 0
        else:
            txt, nt = _text(pair, 500), t
        if txt:
            note[k] = [txt, nt]

    ph = {}
    raw_ph = raw.get("ph") if isinstance(raw.get("ph"), dict) else {}
    for k, ids in raw_ph.items():
        if not _valid_slot_key(k) or not isinstance(ids, (list, tuple)):
            continue
        kept = []
        for pid in ids:
            pid = _text(pid, 64)
            if pid and pid not in kept:
                kept.append(pid)
        if kept:
            ph[k] = kept

    skip = {}
    raw_skip = raw.get("skip") if isinstance(raw.get("skip"), dict) else {}
    for k, pair in raw_skip.items():
        if not _valid_slot_key(k):
            continue
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            txt, st_t = _text(pair[0], 300), _int(pair[1], 0) or 0
        else:
            txt, st_t = _text(pair, 300), t
        if txt:
            skip[k] = [txt, st_t]

    closed = _int(raw.get("closed"), 0) if raw.get("closed") is not None else None
    return {"v": 1, "job": job, "dev": dev, "by": by, "rev": rev, "t": t, "s": s_ref,
            "inst": inst, "ans": ans, "note": note, "ph": ph, "skip": skip, "closed": closed}


def new_job_id():
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    return "J" + "".join(secrets.choice(alphabet) for _ in range(7))


def clean_due(v):
    """A due date 'YYYY-MM-DD' (a date object is accepted); None when empty or not a real date."""
    if isinstance(v, dt.datetime):
        v = v.date()
    if isinstance(v, dt.date):
        return v.isoformat()
    v = _text(v, 10) if isinstance(v, str) else ""
    if not DATE_RE.match(v):
        return None
    try:
        dt.date.fromisoformat(v)
    except ValueError:
        return None
    return v


def clean_area(v):
    """A job extent [minLon, minLat, maxLon, maxLat] (reversed corners are swapped); None when invalid."""
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    x0, y0, x1, y1 = (_num(v[0], -180, 180), _num(v[1], -90, 90), _num(v[2], -180, 180), _num(v[3], -90, 90))
    if None in (x0, y0, x1, y1):
        return None
    return [round(min(x0, x1), 7), round(min(y0, y1), 7), round(max(x0, x1), 7), round(max(y0, y1), 7)]


def clean_team(v):
    """Up to 12 assignees [{id, n}] (a plain name is accepted); [] when empty."""
    out, seen = [], set()
    for m in v if isinstance(v, (list, tuple)) else ():
        if isinstance(m, str):
            m = {"n": m}
        if not isinstance(m, dict):
            continue
        n, i = _text(m.get("n"), 64), _text(m.get("id"), 64)
        if not n and not i:
            continue
        key = i or n
        if key in seen:
            continue
        seen.add(key)
        out.append({"id": i, "n": n or i})
        if len(out) == MAX_TEAM:
            break
    return out


def clean_tpl(v):
    """Template reference kept on a job {id, rev, title, builtin, base}; None when invalid."""
    if not isinstance(v, dict):
        return None
    tid = _text(v.get("id"), 24)
    rev = _int(v.get("rev"), 1, 1_000_000)
    if not NODE_ID_RE.match(tid) or rev is None:
        return None
    out = {"id": tid, "rev": rev, "title": _text(v.get("title"), 80), "builtin": bool(v.get("builtin"))}
    base = _text(v.get("base"), 24)
    if base and NODE_ID_RE.match(base):
        out["base"] = base
    return out


def job_extras(due=None, area=None, team=None, note="", tpl=None):
    """The optional job.json keys (due, area, team, note, tpl) that are present and valid, cleaned."""
    out = {}
    d = clean_due(due)
    if d:
        out["due"] = d
    a = clean_area(area)
    if a:
        out["area"] = a
    t = clean_team(team)
    if t:
        out["team"] = t
    n = _text(note, 300) if isinstance(note, str) else ""
    if n:
        out["note"] = n
    p = clean_tpl(tpl)
    if p:
        out["tpl"] = p
    return out


def header_values(job_questions, data):
    """Answers to the job-header questions: defaults fill the gaps, then questions hidden by a condition drop out."""
    data = dict(data) if isinstance(data, dict) else {}
    qs = job_questions or ()
    for q in qs:
        if "def" in q and data.get(q["name"]) in (None, ""):
            data[q["name"]] = q["def"]
    cleaned = clean_values(qs, data)
    for q in qs:
        if q.get("if") and not cond_ok(q["if"], cleaned):
            cleaned.pop(q["name"], None)
    return cleaned


def new_job(schema, data=None, title="", loc=None, to="", job_id=None, due=None, area=None, team=None, note="",
            tpl=None):
    """Create a job record with a frozen cleaned schema snapshot."""
    s = clean_schema(schema)
    if job_id is not None:
        if not isinstance(job_id, str):
            raise ValueError("bad job id")
        jid = job_id.strip()
    else:
        jid = new_job_id()
    if not JOB_ID_RE.fullmatch(jid):
        raise ValueError("bad job id")
    cleaned_data = (header_values(s.get("job"), data) if any(("def" in q or "if" in q) for q in s.get("job") or ())
                    else clean_values(s.get("job") or (), data or {}))
    extras = job_extras(due, area, team, note, tpl)
    if not title:
        for q in s.get("job") or ():
            if q.get("title") and cleaned_data.get(q["name"]):
                title = str(cleaned_data[q["name"]])
                break
    if not title:
        title = f"{s['title']} ({jid})"
    loc_out = None
    if isinstance(loc, (list, tuple)) and len(loc) == 2:
        lon, lat = _num(loc[0], -180, 180), _num(loc[1], -90, 90)
        if lon is not None and lat is not None:
            loc_out = [round(lon, 7), round(lat, 7)]
    to_out = _text(to, 64)
    if extras.get("team"):
        to_out = _text(extras["team"][0]["n"], 64)  # `to` stays the first name for older readers
    job = {
        "biruni_job": 1,
        "id": jid,
        "title": _text(title, 80),
        "s": schema_key(s),
        "schema": s,
        "data": cleaned_data,
        "loc": loc_out,
        "to": to_out,
        "st": "open",
        "created": int(time.time() * 1000),
    }
    job.update(extras)
    return job


def merge_states(states, schema=None):
    """Merge state snapshots across devices (highest rev per device; LWW across devices)."""
    by_dev = {}
    for raw in states or ():
        try:
            st = clean_state(raw, schema)
        except ValueError:
            continue
        dev = st["dev"]
        prev = by_dev.get(dev)
        if prev is None or (st["rev"], st["t"]) > (prev["rev"], prev["t"]):
            by_dev[dev] = st

    ordered = sorted(by_dev.values(), key=lambda x: (x["t"], x["rev"], x["dev"]))
    inst = {}
    ans = {}
    note = {}
    ph = {}
    skip = {}
    closed = None
    job_id = ordered[-1]["job"] if ordered else ""
    s_ref = ordered[-1]["s"] if ordered else (schema_key(schema) if schema else "")

    for st in ordered:
        for iid, info in st["inst"].items():
            cur = inst.get(iid)
            if cur is None:
                inst[iid] = dict(info)
            else:
                if info["del"] > cur["del"]:
                    cur["del"] = info["del"]
                if info["t"] >= cur["t"]:
                    cur["o"] = info["o"]
                    cur["t"] = info["t"]
        for k, qmap in st["ans"].items():
            dst = ans.setdefault(k, {})
            for qname, pair in qmap.items():
                cur = dst.get(qname)
                if cur is None or pair[1] >= cur[1]:
                    dst[qname] = list(pair)
        for k, pair in st["note"].items():
            cur = note.get(k)
            if cur is None or pair[1] >= cur[1]:
                note[k] = list(pair)
        for k, ids in st["ph"].items():
            dst = ph.setdefault(k, [])
            for pid in ids:
                if pid not in dst:
                    dst.append(pid)
        for k, pair in st["skip"].items():
            cur = skip.get(k)
            if cur is None or pair[1] >= cur[1]:
                skip[k] = list(pair)
        if st["closed"] is not None:
            if closed is None or st["closed"] > closed:
                closed = st["closed"]

    return {"v": 1, "job": job_id, "dev": "", "by": "", "rev": max((s["rev"] for s in ordered), default=0),
            "t": max((s["t"] for s in ordered), default=0), "s": s_ref,
            "inst": inst, "ans": ans, "note": note, "ph": ph, "skip": skip, "closed": closed,
            "devices": list(by_dev)}


def _instance_title(node, k, ans_map, order):
    q_vals = ans_map.get(k) or {}
    for q in node.get("q") or ():
        if q.get("title"):
            val = q_vals.get(q["name"])
            v = val[0] if isinstance(val, (list, tuple)) else val
            if v not in (None, ""):
                return str(v)
    return f"{node['label']} {order}"


def _rebuild_instances_from_records(inst, records, job_id):
    out = {iid: dict(info) for iid, info in (inst or {}).items()}
    for r in records or ():
        cap = clean_cap(r.get("cap"))
        if not cap or (job_id and cap["j"] != job_id):
            continue
        parent_iid = ""
        for nid, iid, order in cap.get("ch") or ():
            if iid not in out:
                out[iid] = {"n": nid, "p": parent_iid, "o": order, "t": 0, "del": 0}
            parent_iid = iid
    return out


def _question_answered(q, q_vals):
    if q["name"] not in q_vals:
        return False
    raw = q_vals[q["name"]]
    val = raw[0] if isinstance(raw, (list, tuple)) else raw
    if val is None or val == "" or val == []:
        return False
    checked = clean_values([q], {q["name"]: val})
    return q["name"] in checked


def _answer_of(q, q_vals):
    """The cleaned answer of a question (None when unanswered or invalid)."""
    raw = q_vals.get(q["name"])
    val = raw[0] if isinstance(raw, (list, tuple)) else raw
    if val is None or val == "" or val == []:
        return None
    return clean_values([q], {q["name"]: val}).get(q["name"])


def has_conditions(schema):
    """True when any question or node of the schema carries an `if` condition."""
    def walk(nodes):
        for n in nodes or ():
            if n.get("if") or any(q.get("if") for q in n.get("q") or ()) or walk(n.get("nodes")):
                return True
        return False
    return any(q.get("if") for q in schema.get("job") or ()) or walk(schema.get("nodes"))


def _subtree_ids(node):
    ids = {node["id"]}
    for c in node.get("nodes") or ():
        ids |= _subtree_ids(c)
    return ids


def tree(schema, state=None, records=()):
    """Build the evaluated checklist tree from schema, state, and received photo records."""
    s = clean_schema(schema) if not (isinstance(schema, dict) and schema.get("biruni_capture") == 1) else schema
    st = state if isinstance(state, dict) and "inst" in state else (clean_state(state, s) if isinstance(state, dict) and state.get("job") else
                                                                    {"job": "", "inst": {}, "ans": {}, "note": {}, "ph": {}, "skip": {}, "closed": None})
    job_id = st.get("job") or ""
    inst = _rebuild_instances_from_records(st.get("inst") or {}, records, job_id)
    ans_map = st.get("ans") or {}
    note_map = st.get("note") or {}
    ph_map = st.get("ph") or {}
    skip_map = st.get("skip") or {}

    rec_by_slot = {}
    extra_records = []
    all_rec_ids = set()
    for r in records or ():
        if not isinstance(r, dict) or not r.get("id"):
            continue
        cap = clean_cap(r.get("cap"))
        if not cap:
            continue
        if job_id and cap["j"] != job_id:
            continue
        all_rec_ids.add(r["id"])
        if cap["k"] == "*":
            extra_records.append(r)
        else:
            rec_by_slot.setdefault(cap["k"], []).append(r)

    def _skip_reason(k, inherited):
        if inherited:
            return inherited
        pair = skip_map.get(k)
        txt = (pair[0] if isinstance(pair, (list, tuple)) else pair) if pair else ""
        txt = str(txt or "").strip()
        return txt if len(txt) >= MIN_SKIP_LEN else ""

    hidden_nids = set()
    shown_keys = set()
    use_cond = has_conditions(s)

    def _eval_slot(node, iid, path_parts, chain, inherited_skip, order=None, ctx=()):
        nid = node["id"]
        k = f"{iid}:{nid}"
        shown_keys.add(k)
        req = bool(node.get("req", True))
        own_skip = _skip_reason(k, "")
        skip_reason = inherited_skip or own_skip
        skipped = bool(skip_reason)
        pmin, pmax = node.get("photos") or (0, 0)
        slot_recs = rec_by_slot.get(k) or []
        rec_ids = [r["id"] for r in slot_recs]
        state_pids = list(ph_map.get(k) or ())
        all_pids = list(dict.fromkeys(rec_ids + state_pids))
        pending_pids = [pid for pid in state_pids if pid not in all_rec_ids]

        q_all = node.get("q") or ()
        q_vals = ans_map.get(k) or {}
        answers = {}
        missing_q = []
        q_defs = q_all
        hidden_q, hidden_answers, typed = [], {}, {}
        if use_cond:
            own_names = {q["name"] for q in q_all}

            def _look(name):
                if name in own_names:
                    return typed.get(name)
                for d in reversed(ctx):
                    if name in d:
                        return d[name]
                return None

            q_defs = []
            for q in q_all:
                answered = _question_answered(q, q_vals)
                if q.get("if") and not cond_ok(q["if"], _look):
                    hidden_q.append(q["name"])
                    if answered:  # never lose an answer the phone accepted: keep it beside the hidden question
                        raw_v = q_vals[q["name"]]
                        hidden_answers[q["name"]] = raw_v[0] if isinstance(raw_v, (list, tuple)) else raw_v
                    continue
                q_defs.append(q)
                if answered:
                    typed[q["name"]] = _answer_of(q, q_vals)
        for q in q_defs:
            if _question_answered(q, q_vals):
                raw_v = q_vals[q["name"]]
                answers[q["name"]] = raw_v[0] if isinstance(raw_v, (list, tuple)) else raw_v
            elif q.get("req"):
                missing_q.append(q["name"])

        note_pair = note_map.get(k)
        note_txt = (note_pair[0] if isinstance(note_pair, (list, tuple)) else note_pair) if note_pair else ""

        child_ctx = ctx + (typed,) if use_cond else ctx
        children = [c for c in (_eval_node(ch, iid, path_parts, chain, skip_reason, child_ctx)
                                for ch in (node.get("nodes") or ())) if c is not None]
        own_photos_ok = len(all_pids) >= pmin
        own_q_ok = len(missing_q) == 0
        children_ok = all(c["done"] or c["skipped"] or not c["req"] for c in children)
        done = own_photos_ok and own_q_ok and children_ok
        item = {
            "kind": "instance" if order is not None else "node",
            "id": nid,
            "iid": iid,
            "order": order,
            "k": k,
            "label": path_parts[-1],
            "path": list(path_parts),
            "path_label": " › ".join(path_parts),
            "ch": list(chain),
            "req": req,
            "photos": [pmin, pmax],
            "photo_count": len(all_pids),
            "received_count": len(rec_ids),
            "pending_count": len(pending_pids),
            "photo_ids": all_pids,
            "records": slot_recs,
            "q": list(q_defs),
            "answers": answers,
            "missing_q": missing_q,
            "note": note_txt or "",
            "own_skip": own_skip,
            "skip": skip_reason,
            "skipped": skipped,
            "own_done": own_photos_ok and own_q_ok,
            "done": done,
            "children": children,
        }
        if hidden_q:
            item["hidden_q"] = hidden_q
        if hidden_answers:
            item["hidden_answers"] = hidden_answers
        return item

    def _eval_node(node, parent_iid, parent_path, parent_chain, inherited_skip, ctx=()):
        nid = node["id"]
        if node.get("if"):
            def _look_up(name):
                for d in reversed(ctx):
                    if name in d:
                        return d[name]
                return None

            if not cond_ok(node["if"], _look_up):
                hidden_nids.update(_subtree_ids(node))
                return None
        rep = node.get("repeat")
        if not rep:
            return _eval_slot(node, parent_iid, parent_path + [node["label"]], parent_chain, inherited_skip, ctx=ctx)

        k = f"{parent_iid}:{nid}"
        req = bool(node.get("req", True))
        own_skip = _skip_reason(k, "")
        skip_reason = inherited_skip or own_skip
        skipped = bool(skip_reason)
        rmin, rmax = rep["min"], rep["max"]
        live = [(iid, info) for iid, info in inst.items()
                if info.get("n") == nid and (info.get("p") or "") == parent_iid and not info.get("del")]
        live.sort(key=lambda x: (x[1].get("o", 1), x[0]))
        instances = []
        for idx, (iid, info) in enumerate(live, 1):
            order = info.get("o") or idx
            inst_k = f"{iid}:{nid}"
            title = _instance_title(node, inst_k, ans_map, order)
            inst_item = _eval_slot(node, iid, parent_path + [title], parent_chain + [[nid, iid, order]], skip_reason,
                                   order=order, ctx=ctx)
            instances.append(inst_item)

        count_ok = len(instances) >= rmin
        instances_ok = all(it["done"] or it["skipped"] for it in instances)
        done = count_ok and instances_ok
        return {
            "kind": "repeat",
            "id": nid,
            "iid": parent_iid,
            "k": k,
            "label": node["label"],
            "path": parent_path + [node["label"]],
            "path_label": " › ".join(parent_path + [node["label"]]),
            "ch": list(parent_chain),
            "req": req,
            "repeat": {"min": rmin, "max": rmax},
            "instance_count": len(instances),
            "instances": instances,
            "own_skip": own_skip,
            "skip": skip_reason,
            "skipped": skipped,
            "count_ok": count_ok,
            "done": done,
        }

    roots = [r for r in (_eval_node(n, "", [], [], "") for n in (s.get("nodes") or ())) if r is not None]
    extra_ph = list(ph_map.get("*") or ())
    removed = _removed_slots(s, inst, shown_keys | {f"*:{n}" for n in hidden_nids}, ans_map, note_map, ph_map,
                             rec_by_slot)
    if hidden_nids:
        # photos taken before an item became hidden stay visible as extra photos, never lost
        for hk, recs in rec_by_slot.items():
            if hk not in shown_keys and hk.split(":", 1)[1] in hidden_nids:
                extra_records.extend(recs)
        extra_ph += [pid for hk, ids in ph_map.items() if hk != "*" and hk not in shown_keys
                     and hk.split(":", 1)[1] in hidden_nids for pid in ids]
    res = {
        "schema": s,
        "job": job_id,
        "roots": roots,
        "extra_records": extra_records,
        "extra_photo_ids": list(dict.fromkeys([r["id"] for r in extra_records] + extra_ph)),  # as the phone counts them
    }
    if hidden_nids:
        res["hidden"] = sorted(hidden_nids)
    if removed:
        # the photos of a removed item stay with the job as extra photos, marked with the item they were taken for
        have = {r["id"] for r in extra_records}
        extra_records.extend(r for row in removed for r in rec_by_slot.get(row["k"]) or () if r["id"] not in have)
        res["removed"] = removed
        res["removed_photos"] = {pid: row["path_label"] for row in removed for pid in row["photo_ids"]}
    return res


def _removed_slots(schema, inst, shown_keys, ans_map, note_map, ph_map, rec_by_slot):
    """What was recorded for items the job no longer has, because their repeat instance (or one above it) was removed:
    a list of {k, id, path_label, photo_ids, answers: [(question, value)], note} in a stable order. An instance removed
    empty (the phone adds the required ones by itself) gives nothing. Photos of an item the template does not know come
    here too. `shown_keys`: what the tree shows, with "*:<node>" for a node hidden by a condition (not removed)."""
    gone = {}

    def is_gone(iid):
        if iid not in gone:
            gone[iid] = False                   # a loop of parents ends here
            info = inst.get(iid)
            gone[iid] = bool(info) and (bool(info.get("del")) or is_gone(info.get("p") or ""))
        return gone[iid]

    nodes, order = {}, {}

    def walk(items):
        for n in items or ():
            order[n["id"]] = len(order)
            nodes[n["id"]] = n
            walk(n.get("nodes"))

    walk(schema.get("nodes"))
    keys = {k for src in (rec_by_slot, ph_map, ans_map, note_map) for k in src if k != "*" and ":" in k}
    out = []
    for k in keys:
        iid, nid = k.split(":", 1)
        recs = rec_by_slot.get(k) or []
        if k in shown_keys or not (is_gone(iid) or (recs and f"*:{nid}" not in shown_keys)):
            continue
        node = nodes.get(nid) or {}
        questions = {q["name"]: q for q in node.get("q") or ()}
        answers = []
        for name, raw in (ans_map.get(k) or {}).items():
            val = raw[0] if isinstance(raw, (list, tuple)) and raw else raw
            if val not in (None, "", []):
                answers.append((questions.get(name) or {"name": name, "label": name}, val))
        pair = note_map.get(k)
        note = str((pair[0] if isinstance(pair, (list, tuple)) and pair else pair) or "")
        pids = list(dict.fromkeys([r["id"] for r in recs] + list(ph_map.get(k) or ())))
        if not (pids or answers or note):
            continue
        parts, at, seen = [], iid, set()
        while at and at in inst and at not in seen:
            seen.add(at)
            info = inst[at]
            n = nodes.get(info.get("n"))
            if n:
                parts.insert(0, _instance_title(n, f"{at}:{n['id']}", ans_map, info.get("o") or 1))
            at = info.get("p") or ""
        if node and (inst.get(iid) or {}).get("n") != nid:
            parts.append(node["label"])
        said = next((r["cap"]["pl"] for r in recs if (r.get("cap") or {}).get("pl")), "")   # the path the phone wrote
        label = " › ".join(parts) or said or k
        out.append({"k": k, "id": nid, "path_label": label, "photo_ids": pids, "answers": answers, "note": note})
    out.sort(key=lambda r: (order.get(r["id"], len(order)), r["path_label"], r["k"]))
    return out


def missing(schema, state=None, records=()):
    """List every required item that is neither done nor covered by a valid skip reason."""
    t = tree(schema, state, records) if not (isinstance(schema, dict) and "roots" in schema) else schema
    out = []

    def _walk_slot(item):
        if not item["req"] or item["skipped"]:
            return
        need_photos = max(0, item["photos"][0] - item["photo_count"])
        if need_photos > 0 or item["missing_q"]:
            out.append({
                "k": item["k"],
                "id": item["id"],
                "iid": item["iid"],
                "path_label": item["path_label"],
                "reason": "slot",
                "need_photos": need_photos,
                "missing_q": list(item["missing_q"]),
            })
        for ch in item.get("children") or ():
            _walk(ch)

    def _walk(item):
        if not item["req"] or item["skipped"]:
            return
        if item["kind"] == "repeat":
            rmin = item["repeat"]["min"]
            if item["instance_count"] < rmin:
                out.append({
                    "k": item["k"],
                    "id": item["id"],
                    "iid": item["iid"],
                    "path_label": item["path_label"],
                    "reason": "repeat_min",
                    "have": item["instance_count"],
                    "min": rmin,
                })
            for inst_it in item["instances"]:
                _walk_slot(inst_it)
        else:
            _walk_slot(item)

    for r in t["roots"]:
        _walk(r)
    return out


def path_label(schema, state, k, ch=()):
    """Human-readable breadcrumb path ('Floor 2 › Apt 4 › Kitchen') for a slot key."""
    if k == "*":
        return "*"
    t = tree(schema, state)
    found = []

    def _find(item):
        if item.get("k") == k and item["kind"] != "repeat":
            found.append(item["path_label"])
            return
        for sub in item.get("instances") or item.get("children") or ():
            _find(sub)

    for r in t["roots"]:
        _find(r)
        if found:
            return found[0]

    s = clean_schema(schema) if not (isinstance(schema, dict) and schema.get("biruni_capture") == 1) else schema
    node_map = {}

    def _map(nodes):
        for n in nodes:
            node_map[n["id"]] = n
            if n.get("nodes"):
                _map(n["nodes"])

    _map(s.get("nodes") or ())
    ans_map = (state.get("ans") if isinstance(state, dict) else None) or {}
    parts = []
    for nid, iid, order in ch or ():
        n = node_map.get(nid)
        if n:
            parts.append(_instance_title(n, f"{iid}:{nid}", ans_map, order))
    target_nid = k.split(":", 1)[1] if ":" in k else k
    if target_nid in node_map and (not ch or ch[-1][0] != target_nid):
        parts.append(node_map[target_nid]["label"])
    return " › ".join(parts)


def stats(schema, state=None, records=()):
    """Roll up instance counts, choice/yesno tallies, integer sums, photos per section, and skipped items."""
    t = tree(schema, state, records) if not (isinstance(schema, dict) and "roots" in schema) else schema
    instances = {}
    choices = {}
    sums = {}
    section_photos = {}
    skipped = []

    def _tally_slot(item, root_label):
        if item.get("own_skip"):
            skipped.append({"k": item["k"], "path_label": item["path_label"], "reason": item["own_skip"]})
        section_photos[root_label] = section_photos.get(root_label, 0) + item["photo_count"]
        for q in item.get("q") or ():
            qname, qtype = q["name"], q["type"]
            if qname not in item["answers"]:
                continue
            val = item["answers"][qname]
            key = f"{item['id']}.{qname}"
            if qtype in ("choice", "yesno"):
                bucket = choices.setdefault(key, {})
                sval = "yes" if val is True else "no" if val is False else str(val)
                bucket[sval] = bucket.get(sval, 0) + 1
            elif qtype == "multi":
                bucket = choices.setdefault(key, {})
                for part in (val if isinstance(val, list) else str(val).split(";")):
                    part = part.strip()
                    if part:
                        bucket[part] = bucket.get(part, 0) + 1
            elif qtype in ("integer", "number"):
                try:
                    num_v = int(val) if qtype == "integer" else float(val)
                    sums[key] = sums.get(key, 0) + num_v
                except (TypeError, ValueError):
                    pass
        for ch in item.get("children") or ():
            _walk(ch, root_label)

    def _walk(item, root_label):
        if item["kind"] == "repeat":
            if item.get("own_skip"):
                skipped.append({"k": item["k"], "path_label": item["path_label"], "reason": item["own_skip"]})
            instances[item["id"]] = instances.get(item["id"], 0) + item["instance_count"]
            for inst_it in item["instances"]:
                _tally_slot(inst_it, root_label)
        else:
            _tally_slot(item, root_label)

    for r in t["roots"]:
        section_photos.setdefault(r["label"], 0)
        _walk(r, r["label"])

    miss = missing(t)
    return {
        "instances": instances,
        "choices": choices,
        "sums": sums,
        "section_photos": section_photos,
        "extra_photos": len(set(t.get("extra_photo_ids") or ()) | set(t.get("removed_photos") or ())),
        "skipped": skipped,
        "missing": miss,
        "complete": len(miss) == 0,
    }


def progress_counts(schema, state=None, records=()):
    """Compute checklist completion counts and percent (matches phone capProgress + missing)."""
    t = tree(schema, state, records) if not (isinstance(schema, dict) and "roots" in schema) else schema
    done = [0]
    total = [0]

    def _walk_slot(it):
        if not (it.get("children")) or it["photos"][0] > 0 or len(it.get("q") or ()) > 0:
            if it["req"] or it["own_done"] or it["skipped"]:
                total[0] += 1
                if it["own_done"] or it["skipped"]:
                    done[0] += 1
        for ch in it.get("children") or ():
            _walk(ch)

    def _walk(it):
        if it["kind"] == "repeat":
            if it["req"] and it["instance_count"] < it["repeat"]["min"]:
                total[0] += it["repeat"]["min"] - it["instance_count"]
            for sub in it["instances"]:
                _walk_slot(sub)
        else:
            _walk_slot(it)

    for r in t["roots"]:
        _walk(r)

    miss = missing(t)
    if len(miss) == 0:
        # items inside a skipped instance are covered by its reason: nothing is left, so the counts agree with 100 %
        done[0] = total[0]
        pct = 100
    elif total[0] > 0:
        pct = min(99, round(100 * done[0] / total[0]))
    else:
        pct = 0
    return {"done": done[0], "total": total[0], "missing": len(miss), "percent": pct}


def duplicate_instances(schema, state=None, records=()):
    """Detect duplicate repeat instances (e.g. two surveyors offline creating the same order/title instance)."""
    t = tree(schema, state, records) if not (isinstance(schema, dict) and "roots" in schema) else schema
    dups = []

    def _walk(it):
        if it["kind"] == "repeat":
            by_label = {}
            by_order = {}
            for inst_it in it["instances"]:
                by_label.setdefault(inst_it["label"], []).append(inst_it)
                if inst_it.get("order") is not None:
                    by_order.setdefault(inst_it["order"], []).append(inst_it)
            seen_iids = set()
            for group in list(by_label.values()) + list(by_order.values()):
                if len(group) > 1:
                    iids = tuple(sorted(g["iid"] for g in group))
                    if iids not in seen_iids:
                        seen_iids.add(iids)
                        dups.append({
                            "repeat_id": it["id"],
                            "repeat_k": it["k"],
                            "path_label": group[0]["path_label"],
                            "iids": [g["iid"] for g in group],
                            "instances": group,
                        })
            for inst_it in it["instances"]:
                for ch in inst_it.get("children") or ():
                    _walk(ch)
        else:
            for ch in it.get("children") or ():
                _walk(ch)

    for r in t["roots"]:
        _walk(r)
    return dups


def schema_digest(schema, n=12):
    """First n hex characters of a digest of the cleaned schema (content identity, independent of key order)."""
    s = clean_schema(schema)
    raw = json.dumps(s, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:n]


def payload_schema_key(s, schemas):
    """The key a cleaned schema gets in a phone payload: `id@rev`, or `id@rev.<hex>` when another schema with
    different content already holds `id@rev` (at most 40 characters, which clean_state allows)."""
    key = schema_key(s)
    if key not in schemas or schemas[key] == s:
        return key
    for n in (4, 5, 6, 7):
        alt = f"{key}.{schema_digest(s, n)}"
        if alt not in schemas or schemas[alt] == s:
            return alt
    raise ValueError(f"schema key collision for {key}")


def cap_payload(jobs, limit=MAX_CAP):
    """Build the guide.cap dictionary for open jobs; raises ValueError if it exceeds limit bytes."""
    schemas = {}
    job_list = []
    for j in jobs or ():
        if not isinstance(j, dict) or j.get("st", "open") != "open":
            continue
        s = clean_schema(j["schema"])
        skey = payload_schema_key(s, schemas)
        schemas[skey] = s
        entry = {
            "id": j["id"],
            "title": _text(j.get("title"), 80) or j["id"],
            "s": skey,
            "data": j.get("data") or {},
            "loc": j.get("loc"),
            "to": _text(j.get("to"), 64),
            "st": "open",
        }
        due = clean_due(j.get("due"))
        if due:
            entry["due"] = due
        names = [m["n"] for m in clean_team(j.get("team"))]
        if names:
            entry["team"] = names
        job_list.append(entry)
    if not job_list:
        return None
    payload = {"v": 1, "schemas": schemas, "jobs": job_list}
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > limit:
        raise ValueError(f"capture payload ({len(raw)} bytes) exceeds limit ({limit} bytes)")
    return payload


# ---------------------------------------------------------------------------------------------------------------
# Review marks, summaries and the derived job status (all pure: the office UI only draws them)

def review_items(schema, state=None, records=()):
    """Answers the phone accepted that break a question's own length or pattern: [{k, path_label, q, why}].

    The office flags them («للمراجعة») and never changes or drops the answer."""
    t = tree(schema, state, records) if not (isinstance(schema, dict) and "roots" in schema) else schema
    out = []

    def slot(item):
        for q in item.get("q") or ():
            if q["name"] not in item["answers"] or not (q.get("len") or q.get("pat")):
                continue
            val = str(item["answers"][q["name"]])
            ln = q.get("len")
            if ln and not ln[0] <= len(val) <= ln[1]:
                out.append({"k": item["k"], "path_label": item["path_label"], "q": q["name"], "why": "len"})
            elif q.get("pat") and not pattern_ok(q["pat"], val):
                out.append({"k": item["k"], "path_label": item["path_label"], "q": q["name"], "why": "pat"})
        for ch in item.get("children") or ():
            walk(ch)

    def walk(item):
        if item["kind"] == "repeat":
            for it in item["instances"]:
                slot(it)
        else:
            slot(item)

    for r in t["roots"]:
        walk(r)
    return out


_ARABIC_DIGITS = {ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
_ARABIC_DIGITS.update({ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")})


def pattern_ok(preset, text):
    """True when `text` matches a TEXT_PATTERNS preset (Arabic digits and spaces/dashes are tolerated)."""
    rx = TEXT_PATTERNS.get(preset)
    if rx is None:
        return True
    t = str(text).strip().translate(_ARABIC_DIGITS)
    if preset in ("digits", "phone_eg", "phone_sa", "nid_eg", "nid_sa"):
        t = re.sub(r"[\s\-]", "", t)
    return bool(re.match(rx, t))


def schema_features(schema):
    """Sorted names of the phone-side features a schema uses (what an older phone page would not honour).

    hint, unit, dec, default, cond, len, pat, other, node_hint, shot, pages, new_types."""
    s = clean_schema(schema) if not (isinstance(schema, dict) and schema.get("biruni_capture") == 1) else schema
    f = set()

    def qs(lst):
        for q in lst or ():
            for key, name in (("hint", "hint"), ("unit", "unit"), ("dec", "dec"), ("def", "default"), ("if", "cond"),
                              ("len", "len"), ("pat", "pat"), ("other", "other")):
                if key in q:
                    f.add(name)
            if q.get("type") in NEW_TYPES:
                f.add("new_types")

    def walk(nodes):
        for n in nodes or ():
            qs(n.get("q"))
            for key, name in (("hint", "node_hint"), ("shot", "shot"), ("if", "cond")):
                if key in n:
                    f.add(name)
            walk(n.get("nodes"))

    qs(s.get("job"))
    walk(s.get("nodes"))
    if (s.get("ui") or {}).get("pages"):
        f.add("pages")
    return sorted(f)


def schema_summary(schema):
    """Numbers for a gallery card or a lint: nodes, leaves, repeats, questions, photo range, depth, bytes, features."""
    s = clean_schema(schema) if not (isinstance(schema, dict) and schema.get("biruni_capture") == 1) else schema
    c = {"nodes": 0, "leaves": 0, "repeats": 0, "questions": 0, "required_questions": 0, "depth": 0,
         "required_nodes": 0}

    def walk(nodes, depth, mult_min, mult_max):
        pmin = pmax = 0
        for n in nodes:
            c["nodes"] += 1
            c["depth"] = max(c["depth"], depth)
            c["required_nodes"] += 1 if n.get("req", True) else 0
            rep = n.get("repeat")
            mn, mx = mult_min, mult_max
            if rep:
                c["repeats"] += 1
                mn, mx = mult_min * rep["min"], mult_max * rep["max"]
            if not n.get("nodes"):
                c["leaves"] += 1
            for q in n.get("q") or ():
                if q["type"] != "info":
                    c["questions"] += 1
                    c["required_questions"] += 1 if q.get("req") else 0
            ph = n.get("photos") or (0, 0)
            pmin += ph[0] * mn
            pmax += ph[1] * mx
            a, b = walk(n.get("nodes") or (), depth + 1, mn, mx)
            pmin, pmax = pmin + a, pmax + b
        return pmin, pmax

    pmin, pmax = walk(s.get("nodes") or (), 1, 1, 1)
    return {"nodes": c["nodes"], "leaves": c["leaves"], "repeats": c["repeats"], "depth": c["depth"],
            "questions": c["questions"], "required_questions": c["required_questions"],
            "job_questions": len([q for q in s.get("job") or () if q["type"] != "info"]),
            "required_nodes": c["required_nodes"], "photos_min": pmin, "photos_max": pmax,
            "bytes": len(json.dumps(s, ensure_ascii=False, separators=(",", ":")).encode("utf-8")),
            "features": schema_features(s)}


JOB_STATES = ("not_started", "active", "ready", "late", "closed", "unknown")


def job_status(job, counts=None, today=None):
    """The derived state of a job: not_started, active, ready (to close), late, closed or unknown.

    `counts` is progress_counts() output; add "photos" (and/or "answers") with the real counts so that an item that is
    optional from the start does not make an untouched job look started. None when there is no readable progress.
    Order: closed, unknown, ready (nothing missing and something done), late (open, past due), not_started, active."""
    if not isinstance(job, dict) or job.get("unknown"):
        return "unknown"
    if job.get("st") == "closed":
        return "closed"
    if not isinstance(counts, dict):
        return "unknown"
    if "photos" in counts or "answers" in counts:  # real activity beats `done` (optional items count as done at once)
        started = bool(counts.get("photos") or counts.get("answers"))
    else:
        started = bool(counts.get("done"))
    if started and not counts.get("missing"):
        return "ready"
    due = clean_due(job.get("due"))
    if due:
        if today is None:
            today = dt.date.today()
        today = clean_due(today)
        if today and due < today:
            return "late"
    return "active" if started else "not_started"
