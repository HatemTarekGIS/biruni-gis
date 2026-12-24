"""The document behind the template editor: add, move, remove and duplicate items and questions, set their
properties, undo and redo, and turn the draft back into a schema (no widgets).

The draft is a plain dict shaped like a capture schema, but it may be unfinished (an empty label, a choice question
with no choices). `to_schema()` only returns it when `capture.clean_schema` accepts it AND nothing would be dropped
silently; `lint()` lists what is wrong in plain language, with a `ref` for each problem so the editor can select the
row. The editor always rebuilds its outline from this document after any change, so a drag and drop can never leave
the tree and the document disagreeing.

Refs name a thing in the draft:
    ("template",)                 the template itself (title, description, GPS rule, pages)
    ("node", node_id)             an item (a node of the tree)
    ("q", scope, name)            a question; scope is a node id, or "" for the job-data questions
Undo and redo keep whole snapshots (a schema is 48 KB at most); typing in one field is merged into one step when
the caller passes the same `coalesce` key."""
import copy
import re

from ..i18n import tr
from . import capture, capture_library
from .capture import (FIELD_TYPES, MAX_DEPTH, MAX_FIELDS, MAX_NODES, MAX_PHOTOS, MAX_REPEAT, NAME_RE, NEW_TYPES,
                      NODE_ID_RE, RESERVED, clean_schema, schema_features)

UNDO_LIMIT = 100
KIND_SECTION, KIND_REPEAT, KIND_PHOTO = "section", "repeat", "photo"
TEMPLATE = ("template",)
NODE_KEYS = ("label", "req", "photos", "repeat", "hint", "shot", "if", "gps")
QUESTION_KEYS = ("label", "type", "req", "title", "choices", "min", "max", "hint", "unit", "dec", "def", "len", "pat",
                 "other", "if")
META_KEYS = ("desc", "icon", "note", "tags", "base", "cat")
# the phone features each Tier B key needs (capture.schema_features names)
FEATURE_OF_Q = {"hint": "hint", "unit": "unit", "dec": "dec", "def": "default", "if": "cond", "len": "len",
                "pat": "pat", "other": "other"}
FEATURE_OF_NODE = {"hint": "node_hint", "shot": "shot", "if": "cond"}


class EditRefused(ValueError):
    """An edit the template rules do not allow; the message is a one-line reason for the user."""


def node_ref(nid):
    return ("node", nid)


def q_ref(scope, name):
    return ("q", scope or "", name)


def type_names():
    """(type, display name) of every question type, in the order the palette shows them."""
    return (("text", tr("Text")), ("number", tr("Number")), ("integer", tr("Whole number")),
            ("choice", tr("One choice")), ("multi", tr("Several choices")), ("yesno", tr("Yes / No")),
            ("date", tr("Date")), ("barcode", tr("Barcode or QR code")), ("time", tr("Time")),
            ("longtext", tr("Long text")), ("info", tr("Note for the surveyor")))


def type_name(t):
    return dict(type_names()).get(t, str(t))


def feature_names():
    """Plain names of the phone features, for the 'the phone page does not support yet' warning."""
    return {"hint": tr("help text"), "unit": tr("units"), "dec": tr("decimal places"), "default": tr("default values"),
            "cond": tr("conditions"), "len": tr("text length"), "pat": tr("text patterns"),
            "other": tr("the free-text choice"), "node_hint": tr("item instructions"), "shot": tr("photo guidance"),
            "pages": tr("page-by-page mode"), "new_types": tr("the new question types")}


def node_kind(node):
    if node.get("repeat"):
        return KIND_REPEAT
    ph = node.get("photos")
    if ph and ph[1] > 0:
        return KIND_PHOTO
    return KIND_SECTION


def unique_id(base, taken):
    """A valid node id derived from `base` that is not in `taken`."""
    stem = re.sub(r"[^a-z0-9_]+", "_", str(base or "").lower()).strip("_") or "item"
    if not stem[0].isalpha():
        stem = "i_" + stem
    stem = re.sub(r"_\d+$", "", stem)[:18].rstrip("_") or "item"
    cand, i = stem, 2
    while cand in taken or not NODE_ID_RE.fullmatch(cand):
        cand = f"{stem}_{i}"
        i += 1
    return cand


def _column_name(label, taken):
    return capture._column_name(str(label)[:60], set(taken))  # noqa: SLF001 - the same naming the cleaner uses


def _label_copy(label):
    return tr("{label} (copy)").format(label=label)[:60]


def blank_schema(taken_ids=(), title=None):
    """A small valid template to start from: one job question and one photo item."""
    return {"biruni_capture": 1, "id": capture_library.unique_id("my_template", set(taken_ids)), "rev": 1,
            "title": title or tr("New template"),
            "job": [{"name": "job_no", "label": tr("Job number"), "type": "text", "req": True, "title": True}],
            "nodes": [{"id": "photo", "label": tr("Photo item"), "req": True, "photos": [1, 1]}]}


class EditorDoc:
    """A template being edited. `schema` is anything `clean_schema` takes (a built-in, an office template);
    `meta` is the gallery data kept beside it (`capture_library.clean_meta` keys)."""

    def __init__(self, schema=None, meta=None, taken_ids=()):
        s = clean_schema(schema if schema is not None else blank_schema(taken_ids))
        s.pop("biruni_capture", None)
        self._d = copy.deepcopy(s)
        self._meta = capture_library.clean_meta(meta)
        self._meta.pop("updated", None)
        self._undo, self._redo = [], []
        self._last_key = None
        self._listeners = []
        self._saved = self._snap()

    # ---- state ------------------------------------------------------------------------------------------------
    def _snap(self):
        return copy.deepcopy((self._d, self._meta))

    def _restore(self, snap):
        d, m = copy.deepcopy(snap)
        self._d, self._meta = d, m

    @property
    def dirty(self):
        return (self._d, self._meta) != self._saved

    def mark_saved(self):
        """Call after the draft was written to the library: it is the clean state now."""
        self._saved = self._snap()

    def subscribe(self, fn):
        """`fn(kind, ref)` is called after every change; kind is 'structure', 'prop', 'settings' or 'history'."""
        self._listeners.append(fn)

    def _emit(self, kind, ref=None):
        for fn in list(self._listeners):
            fn(kind, ref)

    def _do(self, kind, fn, ref=None, coalesce=None):
        before = self._snap()
        try:
            out = fn()
        except Exception:
            self._restore(before)
            raise
        if (self._d, self._meta) == before:
            return out
        if not (coalesce and coalesce == self._last_key and self._undo):
            self._undo.append(before)
            del self._undo[:-UNDO_LIMIT]
        self._last_key = coalesce
        self._redo.clear()
        self._emit(kind, ref)
        return out

    @property
    def can_undo(self):
        return bool(self._undo)

    @property
    def can_redo(self):
        return bool(self._redo)

    def break_coalesce(self):
        """The next property edit starts a new undo step (call when the selection changes)."""
        self._last_key = None

    def undo(self):
        if not self._undo:
            return False
        self._redo.append(self._snap())
        self._restore(self._undo.pop())
        self._last_key = None
        self._emit("history", None)
        return True

    def redo(self):
        if not self._redo:
            return False
        self._undo.append(self._snap())
        self._restore(self._redo.pop())
        self._last_key = None
        self._emit("history", None)
        return True

    # ---- reading ----------------------------------------------------------------------------------------------
    @property
    def id(self):
        return self._d["id"]

    @property
    def rev(self):
        return self._d["rev"]

    @property
    def title(self):
        return self._d["title"]

    @property
    def meta(self):
        return dict(self._meta)

    @property
    def gps(self):
        return copy.deepcopy(self._d.get("gps"))

    @property
    def pages(self):
        return bool((self._d.get("ui") or {}).get("pages"))

    @property
    def job_questions(self):
        return self._d.setdefault("job", [])

    @property
    def nodes(self):
        return self._d["nodes"]

    def walk(self):
        """Yield (node, depth, parent_id) for every node, parents first."""
        def go(lst, depth, parent):
            for n in lst:
                yield n, depth, parent
                yield from go(n.get("nodes") or (), depth + 1, n["id"])
        yield from go(self._d["nodes"], 1, "")

    def node_ids(self):
        return [n["id"] for n, _d, _p in self.walk()]

    def count_nodes(self):
        return sum(1 for _ in self.walk())

    def find_node(self, nid):
        """(node, siblings list, parent node or None) or raises KeyError."""
        def go(lst, parent):
            for n in lst:
                if n["id"] == nid:
                    return n, lst, parent
                hit = go(n.get("nodes") or (), n)
                if hit:
                    return hit
            return None
        hit = go(self._d["nodes"], None)
        if hit is None:
            raise KeyError(nid)
        return hit

    def node(self, nid):
        return self.find_node(nid)[0]

    def has_node(self, nid):
        try:
            self.find_node(nid)
            return True
        except KeyError:
            return False

    def depth_of(self, nid):
        for n, d, _p in self.walk():
            if n["id"] == nid:
                return d
        raise KeyError(nid)

    def _questions(self, scope, create=False):
        if not scope:
            return self._d.setdefault("job", [])
        n = self.node(scope)
        if create:
            return n.setdefault("q", [])
        return n.get("q") or []

    def questions(self, scope):
        return self._questions(scope)

    def question(self, scope, name):
        for q in self._questions(scope):
            if q["name"] == name:
                return q
        raise KeyError((scope, name))

    def has_ref(self, ref):
        try:
            if ref[0] == "template":
                return True
            if ref[0] == "node":
                return self.has_node(ref[1])
            if ref[0] == "q":
                self.question(ref[1], ref[2])
                return True
        except (KeyError, IndexError):
            pass
        return False

    def parent_of(self, ref):
        """The scope a ref sits in: a node id, "" for the root / job data, None for the template."""
        if ref[0] == "node":
            p = self.find_node(ref[1])[2]
            return p["id"] if p else ""
        if ref[0] == "q":
            return ref[1]
        return None

    def siblings(self, ref):
        """The list a ref lives in (nodes of its parent, or the questions of its scope)."""
        if ref[0] == "node":
            return self.find_node(ref[1])[1]
        if ref[0] == "q":
            return self._questions(ref[1])
        raise KeyError(ref)

    def index_of(self, ref):
        lst = self.siblings(ref)
        key = (lambda x: x["id"]) if ref[0] == "node" else (lambda x: x["name"])
        want = ref[1] if ref[0] == "node" else ref[2]
        for i, x in enumerate(lst):
            if key(x) == want:
                return i
        raise KeyError(ref)

    def _height(self, node):
        return 1 + max((self._height(c) for c in node.get("nodes") or ()), default=0)

    def _subtree_size(self, node):
        return 1 + sum(self._subtree_size(c) for c in node.get("nodes") or ())

    def _subtree_ids(self, node):
        out = {node["id"]}
        for c in node.get("nodes") or ():
            out |= self._subtree_ids(c)
        return out

    def condition_scope(self, ref):
        """The questions a show-if condition on `ref` may refer to: [{name, label, type, choices}], in the order the
        cleaner accepts them (earlier questions of the same list, and the questions of the parents)."""
        out = []

        def add(q):
            out.append({"name": q["name"], "label": q["label"], "type": q["type"], "choices": list(q.get("choices") or ())})

        def ancestors(nid):
            chain = []
            p = self.find_node(nid)[2] if nid else None
            while p is not None:
                chain.append(p)
                p = self.find_node(p["id"])[2]
            return list(reversed(chain))

        if ref[0] == "q":
            scope, name = ref[1], ref[2]
            for a in (ancestors(scope) if scope else ()):
                for q in a.get("q") or ():
                    add(q)
            if scope:
                for q in self._questions(scope):
                    if q["name"] == name:
                        break
                    add(q)
            else:
                for q in self._questions(""):
                    if q["name"] == name:
                        break
                    add(q)
        elif ref[0] == "node":
            for a in ancestors(ref[1]):
                for q in a.get("q") or ():
                    add(q)
        return [c for c in out if c["type"] != "info"]

    # ---- adding -----------------------------------------------------------------------------------------------
    def _new_node(self, kind, label=None):
        taken = set(self.node_ids())
        base = {KIND_SECTION: "section", KIND_REPEAT: "group", KIND_PHOTO: "photo"}[kind]
        nid = unique_id(base, taken)
        if kind == KIND_PHOTO:
            return {"id": nid, "label": label or tr("Photo item"), "req": True, "photos": [1, 1]}
        if kind == KIND_REPEAT:
            return {"id": nid, "label": label or tr("Repeating group"), "req": True, "repeat": {"min": 1, "max": 10},
                    "q": [{"name": _column_name(tr("Name"), ()), "label": tr("Name"), "type": "text", "req": True,
                           "title": True}]}
        return {"id": nid, "label": label or tr("Section"), "req": True}

    def _check_room_for_node(self, parent, extra_depth_nodes=1, extra_count=1):
        depth = 0 if not parent else self.depth_of(parent)
        if depth + extra_depth_nodes > MAX_DEPTH:
            raise EditRefused(tr("Items can be nested {n} levels deep at most").format(n=MAX_DEPTH))
        if self.count_nodes() + extra_count > MAX_NODES:
            raise EditRefused(tr("A template can hold {n} items at most").format(n=MAX_NODES))

    def add_node(self, kind=KIND_SECTION, parent="", index=None, label=None):
        """Add an item (section, repeating group or photo item) under `parent` ("" = top level); returns its id."""
        if kind not in (KIND_SECTION, KIND_REPEAT, KIND_PHOTO):
            raise ValueError(kind)
        if parent and not self.has_node(parent):
            raise EditRefused(tr("There is no such item"))
        self._check_room_for_node(parent)
        box = {}

        def go():
            n = self._new_node(kind, label)
            lst = self.find_node(parent)[0].setdefault("nodes", []) if parent else self._d["nodes"]
            i = len(lst) if index is None else max(0, min(int(index), len(lst)))
            lst.insert(i, n)
            box["id"] = n["id"]
        self._do("structure", go)
        return box["id"]

    def add_question(self, scope, qtype="text", index=None, label=None):
        """Add a question to a node (or to the job data when scope is ""); returns its name."""
        if qtype not in FIELD_TYPES:
            raise ValueError(qtype)
        if scope and not self.has_node(scope):
            raise EditRefused(tr("A question must be inside an item"))
        if len(self._questions(scope)) >= MAX_FIELDS:
            raise EditRefused(tr("An item can hold {n} questions at most").format(n=MAX_FIELDS))
        box = {}

        def go():
            lst = self._questions(scope, create=True)
            text = (label or type_name(qtype))[:60]
            q = {"name": _column_name(text, {x["name"] for x in lst}), "label": text, "type": qtype,
                 "req": False}
            if qtype in ("choice", "multi"):
                q["choices"] = [tr("Option 1"), tr("Option 2")]
            if qtype == "info":
                q.pop("req")
            i = len(lst) if index is None else max(0, min(int(index), len(lst)))
            lst.insert(i, q)
            box["name"] = q["name"]
        self._do("structure", go)
        return box["name"]

    # ---- removing, duplicating, moving ------------------------------------------------------------------------
    def remove(self, ref):
        """Remove an item (with everything inside it) or a question."""
        if ref[0] == "node":
            def go():
                n, lst, parent = self.find_node(ref[1])
                lst.remove(n)
                if parent is not None and not lst:
                    parent.pop("nodes", None)
            self._do("structure", go)
        elif ref[0] == "q":
            def go():
                lst = self._questions(ref[1])
                lst[:] = [q for q in lst if q["name"] != ref[2]]
                if ref[1] and not lst:
                    self.node(ref[1]).pop("q", None)
            self._do("structure", go)
        else:
            raise EditRefused(tr("This cannot be removed"))

    def _fresh_subtree(self, node, taken):
        c = copy.deepcopy(node)

        def go(n):
            n["id"] = unique_id(n["id"], taken)
            taken.add(n["id"])
            for ch in n.get("nodes") or ():
                go(ch)
        go(c)
        return c

    def duplicate(self, ref):
        """Copy an item (with its contents) or a question right after the original; returns the new ref."""
        box = {}
        if ref[0] == "node":
            n, lst, parent = self.find_node(ref[1])
            self._check_room_for_node(parent["id"] if parent else "", extra_depth_nodes=self._height(n),
                                      extra_count=self._subtree_size(n))

            def go():
                taken = set(self.node_ids())
                c = self._fresh_subtree(n, taken)
                c["label"] = _label_copy(n["label"])
                lst.insert(lst.index(n) + 1, c)
                box["ref"] = node_ref(c["id"])
        elif ref[0] == "q":
            lst0 = self._questions(ref[1])
            if len(lst0) >= MAX_FIELDS:
                raise EditRefused(tr("An item can hold {n} questions at most").format(n=MAX_FIELDS))

            def go():
                lst = self._questions(ref[1])
                q = self.question(ref[1], ref[2])
                c = copy.deepcopy(q)
                c["label"] = _label_copy(q["label"])
                c["name"] = _column_name(c["label"], {x["name"] for x in lst})
                c.pop("title", None)
                lst.insert(lst.index(q) + 1, c)
                box["ref"] = q_ref(ref[1], c["name"])
        else:
            raise EditRefused(tr("This cannot be duplicated"))
        self._do("structure", go)
        return box["ref"]

    def move_node(self, nid, parent="", index=None):
        """Move an item (with its contents) under `parent`; `index` counts positions in the target list before
        the item leaves its old place (None: last)."""
        n, old_lst, _old_parent = self.find_node(nid)
        if parent and not self.has_node(parent):
            raise EditRefused(tr("There is no such item"))
        if parent and parent in self._subtree_ids(n):
            raise EditRefused(tr("An item cannot be moved into itself"))
        pdepth = self.depth_of(parent) if parent else 0
        if pdepth + self._height(n) > MAX_DEPTH:
            raise EditRefused(tr("Items can be nested {n} levels deep at most").format(n=MAX_DEPTH))

        def go():
            tgt = self.find_node(parent)[0].setdefault("nodes", []) if parent else self._d["nodes"]
            pos = len(tgt) if index is None else max(0, min(int(index), len(tgt)))
            if tgt is old_lst and old_lst.index(n) < pos:
                pos -= 1
            old_lst.remove(n)
            if not old_lst:
                op = self._parent_node_of_list(old_lst)
                if op is not None:
                    op.pop("nodes", None)
            tgt.insert(pos, n)
        self._do("structure", go)

    def _parent_node_of_list(self, lst):
        for n, _d, _p in self.walk():
            if n.get("nodes") is lst:
                return n
        return None

    def move_question(self, scope, name, new_scope, index=None):
        """Move a question to another item (or to the job data); returns its new ref."""
        if new_scope and not self.has_node(new_scope):
            raise EditRefused(tr("A question must be inside an item"))
        q = self.question(scope, name)
        if new_scope != scope and len(self._questions(new_scope)) >= MAX_FIELDS:
            raise EditRefused(tr("An item can hold {n} questions at most").format(n=MAX_FIELDS))
        box = {}

        def go():
            src = self._questions(scope)
            tgt = self._questions(new_scope, create=True)
            pos = len(tgt) if index is None else max(0, min(int(index), len(tgt)))
            if tgt is src and src.index(q) < pos:
                pos -= 1
            src.remove(q)
            if scope and not src:
                self.node(scope).pop("q", None)
            if any(x["name"] == q["name"] for x in tgt):
                q["name"] = _column_name(q["label"], {x["name"] for x in tgt})
            tgt.insert(pos, q)
            box["ref"] = q_ref(new_scope, q["name"])
        self._do("structure", go)
        return box["ref"]

    def shift(self, ref, delta):
        """Move an item or question up (-1) or down (+1) among its siblings; False at the end of the list."""
        lst = self.siblings(ref)
        i = self.index_of(ref)
        j = i + int(delta)
        if not (0 <= j < len(lst)):
            return False

        def go():
            lst[i], lst[j] = lst[j], lst[i]
        self._do("structure", go)
        return True

    def outdent(self, nid):
        """Move an item out of its parent, right after it. False when it is already at the top."""
        n, _lst, parent = self.find_node(nid)
        if parent is None:
            return False
        gp = self.find_node(parent["id"])[2]
        gl = self.find_node(parent["id"])[1]
        self.move_node(nid, gp["id"] if gp else "", gl.index(parent) + 1)
        return True

    def indent(self, nid):
        """Move an item into the sibling above it (as its last child). False when there is none."""
        n, lst, _parent = self.find_node(nid)
        i = lst.index(n)
        if i == 0:
            return False
        self.move_node(nid, lst[i - 1]["id"], None)
        return True

    # ---- properties -------------------------------------------------------------------------------------------
    def set_node(self, nid, key, value, coalesce=None):
        """Set one property of an item; None removes it. Keys: label, req, photos [min, max], repeat {min, max},
        hint, shot, if, gps."""
        if key not in NODE_KEYS:
            raise ValueError(key)

        def go():
            n = self.node(nid)
            v = value
            if key == "label":
                n["label"] = str(v or "")[:60]
                return
            if key == "req":
                n["req"] = bool(v)
                return
            if key == "photos":
                if v is None or int(v[1]) <= 0:
                    n.pop("photos", None)
                    return
                lo, hi = max(0, min(int(v[0]), MAX_PHOTOS)), max(0, min(int(v[1]), MAX_PHOTOS))
                n["photos"] = [min(lo, hi), hi]
                return
            if key == "repeat":
                if v is None:
                    n.pop("repeat", None)
                    return
                lo, hi = max(0, min(int(v["min"]), MAX_REPEAT)), max(1, min(int(v["max"]), MAX_REPEAT))
                n["repeat"] = {"min": min(lo, hi), "max": hi}
                return
            if key == "hint":
                v = str(v or "").strip()[:160]
            if v in (None, "", {}, []):
                n.pop(key, None)
            else:
                n[key] = copy.deepcopy(v)
        self._do("prop", go, node_ref(nid), coalesce)

    def _renamed_choices(self, scope, name, names):
        """Conditions on question `name` of `scope`, and its default, follow the new names of its choices."""
        if not names:
            return

        def new(v):
            return names.get(v, v) if isinstance(v, str) else v

        def fix(holder):
            for c in (holder.get("if") or {}).get("c") or ():
                if c.get("q") != name:
                    continue
                if isinstance(c.get("v"), list):
                    c["v"] = [new(v) for v in c["v"]]
                elif "v" in c:
                    c["v"] = new(c["v"])

        def walk(node):
            for q in node.get("q") or ():
                fix(q)
            for child in node.get("nodes") or ():
                fix(child)
                if not any(q["name"] == name for q in child.get("q") or ()):    # its own question of that name hides ours
                    walk(child)

        q = self.question(scope, name)
        if isinstance(q.get("def"), str):
            q["def"] = ";".join(new(x.strip()) for x in q["def"].split(";")) if q["type"] == "multi" else new(q["def"])
        if scope:
            walk(self.node(scope))
        else:
            for other in self.job_questions:
                fix(other)

    def set_question(self, scope, name, key, value, coalesce=None):
        """Set one property of a question; None removes it. Changing `type` fixes up what the new type needs."""
        if key not in QUESTION_KEYS:
            raise ValueError(key)

        def go():
            q = self.question(scope, name)
            v = value
            if key == "label":
                q["label"] = str(v or "")[:60]
                return
            if key == "type":
                if v not in FIELD_TYPES:
                    raise ValueError(v)
                q["type"] = v
                if v in ("choice", "multi") and not q.get("choices"):
                    q["choices"] = [tr("Option 1"), tr("Option 2")]
                if v == "info":
                    q.pop("req", None)
                    q.pop("title", None)
                elif "req" not in q:
                    q["req"] = False
                return
            if key in ("req", "title", "other"):
                if v:
                    q[key] = True
                elif key == "req":
                    q["req"] = False
                else:
                    q.pop(key, None)
                return
            if key == "choices":
                out = []
                for c in v or ():
                    c = str(c).strip()[:60]
                    if c:
                        out.append(c)
                old, q["choices"] = list(q.get("choices") or ()), out[:capture.MAX_CHOICES]
                if len(old) == len(q["choices"]):     # the same places, a new word: renamed (not moved or swapped)
                    self._renamed_choices(scope, name, {a: b for a, b in zip(old, q["choices"])
                                                        if a != b and a not in q["choices"] and b not in old})
                return
            if key in ("min", "max"):
                if v in (None, ""):
                    q.pop(key, None)
                else:
                    q[key] = v
                return
            if key == "dec":
                if v is None:
                    q.pop("dec", None)
                else:
                    q["dec"] = max(0, min(int(v), 6))
                return
            if key == "len":
                if v is None:
                    q.pop("len", None)
                else:
                    q["len"] = [int(v[0]), int(v[1])]
                return
            if key in ("hint", "unit"):
                v = str(v or "").strip()[: 120 if key == "hint" else 12]
            if key == "def" and isinstance(v, str):
                v = v.strip()
            if v in (None, "", {}, []):
                q.pop(key, None)
            else:
                q[key] = copy.deepcopy(v)
        self._do("prop", go, q_ref(scope, name), coalesce)

    def set_title(self, title, coalesce="title"):
        def go():
            self._d["title"] = str(title or "")[:80]
        self._do("settings", go, TEMPLATE, coalesce)

    def set_gps(self, gps):
        def go():
            if gps:
                self._d["gps"] = copy.deepcopy(gps)
            else:
                self._d.pop("gps", None)
        self._do("settings", go, TEMPLATE)

    def set_pages(self, on):
        def go():
            if on:
                self._d["ui"] = {"pages": True}
            else:
                self._d.pop("ui", None)
        self._do("settings", go, TEMPLATE)

    def set_meta(self, key, value, coalesce=None):
        if key not in META_KEYS:
            raise ValueError(key)

        def go():
            if value in (None, "", []):
                self._meta.pop(key, None)
            else:
                self._meta[key] = value if key == "tags" else str(value)
            self._meta = capture_library.clean_meta(self._meta)
        self._do("settings", go, TEMPLATE, coalesce and f"meta:{key}")

    def set_identity(self, sid=None, rev=None, base=None):
        """Used when a built-in is copied or a template is saved under a new id: not an undoable edit."""
        if sid is not None:
            if not NODE_ID_RE.fullmatch(sid):
                raise ValueError("bad template id")
            self._d["id"] = sid
        if rev is not None:
            self._d["rev"] = int(rev)
        if base is not None:
            self._meta["base"] = base
        return self

    # ---- output -----------------------------------------------------------------------------------------------
    def to_raw(self):
        d = copy.deepcopy(self._d)
        d["biruni_capture"] = 1
        return d

    def to_schema(self):
        """The cleaned schema; raises ValueError (with a plain message) when the draft cannot be saved as it is."""
        errs = [p for p in self._blocking() if p["level"] == "error"]
        if errs:
            raise ValueError(errs[0]["msg"])
        try:
            return clean_schema(self.to_raw())
        except ValueError as e:
            raise ValueError(self._friendly(e)) from e

    def to_meta(self):
        return dict(self._meta)

    @staticmethod
    def _friendly(e):
        t = str(e)
        if "48 KB" in t:
            return tr("The template is too large (48 KB at most)")
        if "depth" in t:
            return tr("Items can be nested {n} levels deep at most").format(n=MAX_DEPTH)
        if "200 nodes" in t:
            return tr("A template can hold {n} items at most").format(n=MAX_NODES)
        return tr("The template is not valid: {e}").format(e=t)

    def stats(self):
        """{valid, bytes, nodes, questions, photos_min, photos_max, depth} (numbers only when the draft is valid)."""
        try:
            s = self.to_schema()
        except ValueError:
            return {"valid": False, "nodes": self.count_nodes(), "bytes": None}
        sm = capture.schema_summary(s)
        return {"valid": True, "bytes": sm["bytes"], "nodes": sm["nodes"], "questions": sm["questions"] + sm["job_questions"],
                "photos_min": sm["photos_min"], "photos_max": sm["photos_max"], "depth": sm["depth"]}

    # ---- checking ---------------------------------------------------------------------------------------------
    def _blocking(self):
        out = []

        def add(level, code, ref, msg):
            out.append({"level": level, "code": code, "ref": ref, "msg": msg})

        if not str(self._d.get("title") or "").strip():
            add("error", "no_title", TEMPLATE, tr("Give the template a title"))
        if not self._d.get("nodes"):
            add("error", "no_nodes", TEMPLATE, tr("Add at least one item"))

        def check_qs(lst, scope, owner):
            for q in lst or ():
                ref = q_ref(scope, q["name"])
                if not str(q.get("label") or "").strip():
                    add("error", "q_no_label", ref, tr("A question in «{owner}» has no text").format(owner=owner))
                if q["type"] in ("choice", "multi") and not q.get("choices"):
                    add("error", "no_choices", ref,
                        tr("The question «{label}» needs at least one choice").format(label=q.get("label") or tr("Question")))

        check_qs(self._d.get("job"), "", tr("Job data"))
        for n, _depth, _p in self.walk():
            if not str(n.get("label") or "").strip():
                add("error", "no_label", node_ref(n["id"]), tr("An item has no name"))
            check_qs(n.get("q"), n["id"], n.get("label") or tr("Item"))
        if self.count_nodes() > MAX_NODES:
            add("error", "too_many", TEMPLATE, tr("A template can hold {n} items at most").format(n=MAX_NODES))
        if any(d > MAX_DEPTH for _n, d, _p in self.walk()):
            add("error", "too_deep", TEMPLATE, tr("Items can be nested {n} levels deep at most").format(n=MAX_DEPTH))
        return out

    @staticmethod
    def _ref_of(where):
        if not where:
            return TEMPLATE
        if where.startswith("."):
            return q_ref("", where[1:])
        if "." in where:
            nid, name = where.split(".", 1)
            return q_ref(nid, name)
        return node_ref(where)

    def lint(self, phone_features=None):
        """Problems of the draft in plain language: [{level, code, ref, msg}], errors first. Errors block saving;
        warnings do not. `phone_features` (default: what the phone page declares) drives the 'not supported yet'
        warning."""
        out = self._blocking()
        if not any(p["level"] == "error" for p in out):
            try:
                clean_schema(self.to_raw())
            except ValueError as e:
                out.append({"level": "error", "code": "invalid", "ref": TEMPLATE, "msg": self._friendly(e)})
        if not any(p["level"] == "error" for p in out):
            for p in capture_library.lint(self.to_raw()):
                ref = self._ref_of(p.get("where") or "")
                if not self.has_ref(ref):
                    ref = TEMPLATE
                out.append({"level": p["level"], "code": p["code"], "ref": ref, "msg": p["msg"]})
            have = set(capture_library.phone_features() if phone_features is None else phone_features)
            gap = [f for f in schema_features(clean_schema(self.to_raw())) if f not in have]
            if gap:
                names = feature_names()
                out.append({"level": "warn", "code": "phone_gap", "ref": TEMPLATE,
                            "msg": tr("This template uses {features}, which the phone page does not support yet").format(
                                features=tr(", ").join(names.get(f, f) for f in gap))})
        out.sort(key=lambda p: 0 if p["level"] == "error" else 1)
        return out

    def uses_features(self):
        """Phone features the draft uses (empty when it is not valid yet)."""
        try:
            return schema_features(clean_schema(self.to_raw()))
        except ValueError:
            return []
