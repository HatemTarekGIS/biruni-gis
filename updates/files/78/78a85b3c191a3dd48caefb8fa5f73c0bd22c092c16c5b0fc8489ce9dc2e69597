"""The design being edited: the definition, the undo history, and the rules of the 12-column grid. No Qt in here."""
import copy
import json

from .. import model

COLUMNS = 12
MAX_UNDO = 100
SIZES = {"kpi": (3, 2), "gauge": (3, 3), "sparkline": (3, 2), "line": (6, 4), "area": (6, 4), "bar": (6, 4),
         "pie": (4, 4), "table": (6, 5), "map": (7, 6), "choropleth": (6, 6), "progress": (4, 4),
         "leaderboard": (4, 5), "feed": (4, 5), "text": (12, 1), "filter": (4, 1), "photos": (12, 3)}


def overlap(a, b):
    """Two (x, y, w, h) boxes share a cell."""
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def resolve(rects, fixed=None):
    """Push cards down until none touches another; ``fixed`` (the card being placed) never moves, the others go below it.
    ``rects``: {id: [x, y, w, h]}, changed in place."""
    for _ in range(len(rects) * len(rects) + 8):
        order = sorted(rects, key=lambda k: (rects[k][1], rects[k][0], k != fixed))
        moved = False
        for i, a in enumerate(order):
            for b in order[i + 1:]:
                ra, rb = rects[a], rects[b]
                if not overlap(ra, rb):
                    continue
                if b == fixed:
                    ra[1] = rb[1] + rb[3]
                else:
                    rb[1] = ra[1] + ra[3]
                moved = True
        if not moved:
            break
    return rects


def free_spot(rects, w, h):
    """The first (x, y), reading from the top, where a w x h card fits among ``rects``."""
    y = 0
    while True:
        for x in range(0, COLUMNS - w + 1):
            if not any(overlap((x, y, w, h), r) for r in rects):
                return x, y
        y += 1


class DesignState:
    """``d`` is the definition. ``commit()`` after an edit puts the change on the undo history (one step per call)."""

    def __init__(self, definition):
        self.d = definition
        self._undo = []
        self._redo = []
        self._last = self._dump()

    def _dump(self):
        return json.dumps(self.d, sort_keys=True, ensure_ascii=False)

    # ---- reading ----------------------------------------------------------------------------------------------------------
    def widgets(self):
        return self.d.setdefault("widgets", [])

    def find(self, wid):
        return next((w for w in self.widgets() if w.get("id") == wid), None)

    @staticmethod
    def rect(w):
        return [int(w.get("x", 0)), int(w.get("y", 0)), max(1, int(w.get("w", 1))), max(1, int(w.get("h", 1)))]

    def rects(self):
        return {w["id"]: self.rect(w) for w in self.widgets()}

    def layout_with(self, wid, rect):
        """The layout with card ``wid`` at ``rect`` (x, y, w, h) and the cards it would push moved: {id: [x, y, w, h]}."""
        rects = self.rects()
        x, y, w, h = rect
        w = max(1, min(COLUMNS, w))
        rects[wid] = [max(0, min(COLUMNS - w, x)), max(0, y), w, max(1, h)]
        return resolve(rects, fixed=wid)

    def apply(self, rects):
        for w in self.widgets():
            r = rects.get(w["id"])
            if r:
                w["x"], w["y"], w["w"], w["h"] = r

    def move(self, wid, x, y, w=None, h=None):
        cur = self.rect(self.find(wid))
        self.apply(self.layout_with(wid, [x, y, w if w is not None else cur[2], h if h is not None else cur[3]]))

    def rows(self):
        return max([r[1] + r[3] for r in self.rects().values()] + [0])

    # ---- changing -----------------------------------------------------------------------------------------------------------
    def next_id(self):
        ids = {w.get("id") for w in self.widgets()}
        n = 1
        while f"w{n}" in ids:
            n += 1
        return f"w{n}"

    def add(self, widget):
        """Add a card (a dict without a place is put at the first free spot)."""
        w = widget
        if not w.get("id"):
            w["id"] = self.next_id()
        w.setdefault("w", SIZES.get(w.get("type"), (4, 3))[0])
        w.setdefault("h", SIZES.get(w.get("type"), (4, 3))[1])
        if "x" not in w or "y" not in w:
            w["x"], w["y"] = free_spot(list(self.rects().values()), w["w"], w["h"])
        self.widgets().append(w)
        return w

    def remove(self, wid):
        self.d["widgets"] = [w for w in self.widgets() if w.get("id") != wid]
        self.prune()

    def duplicate(self, wid):
        w = self.find(wid)
        if w is None:
            return None
        c = copy.deepcopy(w)
        c["id"] = self.next_id()
        c.pop("x", None)
        c.pop("y", None)
        return self.add(c)

    def prune(self):
        """Drop the sources and filters nothing uses any more."""
        d = self.d
        keep_f = {(w.get("options") or {}).get("filter") for w in d.get("widgets") or [] if w.get("type") == "filter"}
        d["filters"] = [f for f in d.get("filters") or [] if f.get("id") in keep_f]
        used = {w.get("source") for w in d.get("widgets") or []} | {f.get("source") for f in d.get("filters") or []}
        for w in d.get("widgets") or []:
            for L in (w.get("options") or {}).get("layers") or [] if w.get("type") == "map" else []:
                if isinstance(L, dict):
                    used.add(L.get("source"))
        d["sources"] = {k: v for k, v in (d.get("sources") or {}).items() if k in used}

    def source_for(self, layer_id, flt=""):
        sources = self.d.setdefault("sources", {})
        for sid, s in sources.items():
            if s.get("layer") == layer_id and (s.get("filter") or "") == (flt or ""):
                return sid
        n = 1
        while f"s{n}" in sources:
            n += 1
        sources[f"s{n}"] = {"layer": layer_id, "filter": flt or ""}
        return f"s{n}"

    def filter_for(self, source, field, label=""):
        """The id of the filter on this field (made when there is none)."""
        flts = self.d.setdefault("filters", [])
        for f in flts:
            if f.get("source") == source and f.get("field") == field:
                return f["id"]
        ids = {f.get("id") for f in flts}
        n = 1
        while f"f{n}" in ids:
            n += 1
        flts.append({"id": f"f{n}", "source": source, "field": field, "label": label or field})
        return f"f{n}"

    # ---- history ----------------------------------------------------------------------------------------------------------
    def commit(self):
        """Keep the edit as one undo step. True when something really changed."""
        now = self._dump()
        if now == self._last:
            return False
        self._undo.append(self._last)
        del self._undo[:-MAX_UNDO]
        self._redo.clear()
        self._last = now
        return True

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo(self):
        if not self._undo:
            return False
        self._redo.append(self._last)
        self._last = self._undo.pop()
        self.d = json.loads(self._last)
        return True

    def redo(self):
        if not self._redo:
            return False
        self._undo.append(self._last)
        self._last = self._redo.pop()
        self.d = json.loads(self._last)
        return True

    def problems(self):
        return model.human(self.d)
