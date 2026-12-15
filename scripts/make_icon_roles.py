"""Generate ``app/plugins/biruni/resources/icons/roles.json`` for the Biruni duotone icon engine.

Proposes accent element indices, roles (``brass`` / ``teal``), optional 16% fills
(applied at >= 24 px), and RTL mirror flags according to the identity plan:

1. Hand-drawn icons containing ``#12A594``: that literal maps to the role colour (default ``teal``).
2. Modifier suffixes (``-plus``, ``-import``, ``-export``, ``-up``, ``-down``, ``-search``,
   ``-check``, ``-cog``, ``-pin``, ``-off``, etc.): the modifier elements become ``brass``.
3. Geodata names (``map*``, ``stack*``, ``layers*``, ``polygon``, ``vector*``, ``world*``,
   ``route*``, ``topology*``): the geometry elements become ``teal``.
4. Otherwise the smallest meaningful element (ignoring tiny ``.01`` dots) becomes ``brass``.
5. Single-element icons without ``#12A594`` stay ink (still receiving ``rtl`` if directional).

Any entry already marked ``"by_hand": true`` in ``roles.json`` is preserved verbatim.

Run:
    PYTHONUTF8=1 QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 \\
        engine/bin/python-qgis.bat scripts/make_icon_roles.py
"""
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON_DIR = os.path.join(REPO_ROOT, "app", "plugins", "biruni", "resources", "icons")
ROLES_PATH = os.path.join(ICON_DIR, "roles.json")

_DRAWABLE_TAGS = frozenset({"path", "circle", "rect", "ellipse", "line", "polyline", "polygon"})
_LITERAL_TEAL = "#12a594"

# Explicit RTL mirror list (plan section 2: back, forward, undo, redo, lists, indents,
# send/share arrows, side chevrons, sidebar layouts, logout).
_RTL_MIRROR = frozenset({
    "arrow-back",
    "arrow-back-up",
    "arrow-bar-to-right",
    "arrow-forward",
    "arrow-forward-up",
    "arrow-left",
    "arrow-right",
    "arrows-join",
    "arrows-join-2",
    "biruni/file-export",
    "biruni/file-import",
    "biruni/start-arcgis",
    "file-arrow-right",
    "file-export",
    "file-import",
    "layers/arrange-undo",
    "layout-list",
    "layout-sidebar",
    "list",
    "list-details",
    "list-tree",
    "logout",
    "menu-2",
    "message-2-share",
    "send",
    "share",
    "share-2",
    "stops/chevron-left",
    "stops/chevron-right",
    "text-caption",
})

# Modifier suffixes -> trailing element count (None = detect structurally)
_SUFFIX_TRAILING = (
    ("-cog", 7),
    ("-plus-2", 2),
    ("-plus", 2),
    ("-import", 2),
    ("-export", 2),
    ("-up", 2),
    ("-down", 2),
    ("-search", 2),
    ("-check", 1),
    ("-pin", 2),
    ("-off", 1),
    ("-question", 2),
    ("-dollar", 2),
    ("-share", 2),
    ("-arrow-right", 2),
    ("-push", 2),
    ("-download", 1),
    ("-upload", 1),
    ("-x", 1),
    ("-shield", 1),
    ("-alert", 2),
)

_GEODATA_PREFIXES = ("map", "stack", "layers", "polygon", "vector", "world", "route", "topology")

_TOKEN_RE = re.compile(r"[MmZzLlHhVvCcSsQqTtAa]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def _is_drawable(el):
    tag = el.tag.rsplit("}", 1)[-1]
    if tag not in _DRAWABLE_TAGS:
        return False
    if tag == "path" and el.attrib.get("stroke") == "none":
        d = " ".join(el.attrib.get("d", "").split())
        if d == "M0 0h24v24H0z":
            return False
    return True


def _path_metrics(d):
    """Approximate path stroke length, bbox and closed flag from an SVG ``d`` string."""
    tokens = _TOKEN_RE.findall(d or "")
    i = 0
    n = len(tokens)
    cx = cy = sx = sy = 0.0
    xs, ys = [], []
    length = 0.0
    closed = False
    cmd = None

    def num():
        nonlocal i
        v = float(tokens[i])
        i += 1
        return v

    def add_pt(x, y):
        xs.append(x)
        ys.append(y)

    while i < n:
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd in ("Z", "z"):
                length += math.hypot(sx - cx, sy - cy)
                cx, cy = sx, sy
                closed = True
            continue
        if cmd is None:
            break
        try:
            if cmd in ("M", "m"):
                x, y = num(), num()
                if cmd == "m":
                    x += cx
                    y += cy
                cx, cy = sx, sy = x, y
                add_pt(cx, cy)
                cmd = "L" if cmd == "M" else "l"
            elif cmd in ("L", "l"):
                x, y = num(), num()
                if cmd == "l":
                    x += cx
                    y += cy
                length += math.hypot(x - cx, y - cy)
                cx, cy = x, y
                add_pt(cx, cy)
            elif cmd in ("H", "h"):
                x = num() + (cx if cmd == "h" else 0.0)
                length += abs(x - cx)
                cx = x
                add_pt(cx, cy)
            elif cmd in ("V", "v"):
                y = num() + (cy if cmd == "v" else 0.0)
                length += abs(y - cy)
                cy = y
                add_pt(cx, cy)
            elif cmd in ("C", "c"):
                x1, y1, x2, y2, x, y = num(), num(), num(), num(), num(), num()
                if cmd == "c":
                    x1 += cx; y1 += cy; x2 += cx; y2 += cy; x += cx; y += cy
                length += (math.hypot(x1 - cx, y1 - cy) + math.hypot(x2 - x1, y2 - y1)
                           + math.hypot(x - x2, y - y2)) * 0.85
                add_pt(x1, y1); add_pt(x2, y2); add_pt(x, y)
                cx, cy = x, y
            elif cmd in ("S", "s", "Q", "q"):
                x1, y1, x, y = num(), num(), num(), num()
                if cmd in ("s", "q"):
                    x1 += cx; y1 += cy; x += cx; y += cy
                length += (math.hypot(x1 - cx, y1 - cy) + math.hypot(x - x1, y - y1)) * 0.9
                add_pt(x1, y1); add_pt(x, y)
                cx, cy = x, y
            elif cmd in ("T", "t"):
                x, y = num(), num()
                if cmd == "t":
                    x += cx; y += cy
                length += math.hypot(x - cx, y - cy)
                cx, cy = x, y
                add_pt(cx, cy)
            elif cmd in ("A", "a"):
                rx, ry, _rot, _la, _sw, x, y = num(), num(), num(), num(), num(), num(), num()
                if cmd == "a":
                    x += cx; y += cy
                chord = math.hypot(x - cx, y - cy)
                r = max(abs(rx), abs(ry))
                length += max(chord, math.pi * r) if chord < 1e-3 else max(chord, chord * 1.35)
                add_pt((cx + x) / 2, (cy + y) / 2)
                cx, cy = x, y
                add_pt(cx, cy)
            else:
                i += 1
        except (IndexError, ValueError):
            break

    if not xs:
        return {"len": 0.0, "bbox": (0, 0, 0, 0), "area": 0.0, "closed": closed}
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if math.hypot(cx - sx, cy - sy) < 0.25 and len(xs) >= 3:
        closed = True
    return {"len": length, "bbox": (x0, y0, x1, y1), "area": (x1 - x0) * (y1 - y0), "closed": closed}


def _el_metrics(el):
    tag = el.tag.rsplit("}", 1)[-1]
    if tag == "path":
        return _path_metrics(el.attrib.get("d", ""))
    if tag == "circle":
        cx = float(el.attrib.get("cx", 0))
        cy = float(el.attrib.get("cy", 0))
        r = float(el.attrib.get("r", 0))
        return {"len": 2 * math.pi * r, "bbox": (cx - r, cy - r, cx + r, cy + r),
                "area": 4 * r * r, "closed": True}
    if tag == "rect":
        x = float(el.attrib.get("x", 0))
        y = float(el.attrib.get("y", 0))
        w = float(el.attrib.get("width", 0))
        h = float(el.attrib.get("height", 0))
        return {"len": 2 * (w + h), "bbox": (x, y, x + w, y + h), "area": w * h, "closed": True}
    if tag == "line":
        x1, y1 = float(el.attrib.get("x1", 0)), float(el.attrib.get("y1", 0))
        x2, y2 = float(el.attrib.get("x2", 0)), float(el.attrib.get("y2", 0))
        return {"len": math.hypot(x2 - x1, y2 - y1),
                "bbox": (min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)),
                "area": abs(x2 - x1) * abs(y2 - y1), "closed": False}
    return {"len": 1.0, "bbox": (0, 0, 1, 1), "area": 1.0, "closed": False}


def _is_geodata(base):
    return any(base == p or base.startswith(p + "-") for p in _GEODATA_PREFIXES)


def propose_entry(name, raw_svg):
    """Propose a roles.json dict entry for ``name`` using rules 1-5."""
    entry = {}
    rtl = name in _RTL_MIRROR
    base = name.split("/")[-1]
    has_literal = _LITERAL_TEAL in raw_svg.lower()

    root = ET.fromstring(raw_svg)
    drawables = [el for el in root.iter() if _is_drawable(el)]
    n = len(drawables)
    metrics = [_el_metrics(el) for el in drawables]

    # Rule 1: Hand-drawn icons with literal #12A594 -> teal slot
    if has_literal:
        entry["role"] = "teal"
        if rtl:
            entry["rtl"] = True
        return entry

    # Rule 5: Single-element icons stay ink
    if n <= 1:
        if rtl:
            entry["rtl"] = True
        return entry

    # Rule 2: Modifier suffixes -> trailing modifier elements become brass
    matched_suffix = None
    for suf, count in _SUFFIX_TRAILING:
        if base.endswith(suf):
            matched_suffix = (suf, count)
            break

    if matched_suffix is not None:
        suf, count = matched_suffix
        # Special well-known ordering cases from Tabler
        if base == "arrow-back-up" or base == "arrow-forward-up":
            idxs = [0]
        elif base == "list-check":
            idxs = [0, 1, 2]
        elif base == "list-search":
            idxs = [0, 1]
        elif base == "device-mobile-up":
            idxs = [1, 2]
        elif base == "device-mobile-pin":
            idxs = [2, 3]
        elif base in ("file-export", "file-import"):
            # Only 2 paths: index 0 is folded corner, index 1 is document+arrow; leave corner ink -> accent 0
            idxs = [1] if n > 2 else [0]
        elif suf == "-off":
            # Find the M3 3l18 18 slash
            slash = [i for i, el in enumerate(drawables) if "M3 3l18 18" in (el.attrib.get("d") or "")]
            idxs = slash if slash else [n - 1]
        else:
            k = min(count, n - 1)
            idxs = list(range(n - k, n))
        entry["accent"] = idxs
        entry["role"] = "brass"
        if rtl:
            entry["rtl"] = True
        return entry

    # Well-known action/zoom/measure names covered by plan examples
    if base == "zoom-in" and n == 4:
        entry = {"accent": [1, 2], "role": "brass"}
    elif base == "zoom-out" and n == 3:
        entry = {"accent": [1], "role": "brass"}
    elif base == "zoom-in-area" and n == 9:
        entry = {"accent": [0, 1], "role": "brass"}
    elif base == "ruler-measure" and n == 9:
        entry = {"accent": [6, 7, 8], "role": "brass"}
    # Rule 3: Geodata names -> geometry becomes teal
    elif _is_geodata(base):
        if base in ("stack", "stack-2"):
            entry = {"accent": [0], "role": "teal", "fill": 0}
        elif base in ("polygon", "topology-ring", "vector") and n == 8:
            entry = {"accent": [0, 1, 2, 3], "role": "teal"}
        elif base == "vector-triangle" and n == 6:
            entry = {"accent": [0, 1, 2], "role": "teal"}
        elif base == "vector-spline" and n == 3:
            entry = {"accent": [0, 1], "role": "teal"}
        elif base == "vector-bezier-2" and n == 7:
            entry = {"accent": [6], "role": "teal"}
        elif base in ("route", "route-2") and n == 3:
            entry = {"accent": [2], "role": "teal"}
        elif base == "world" and n == 5:
            entry = {"accent": [1, 2, 3, 4], "role": "teal"}
        elif base == "map" and n == 3:
            entry = {"accent": [1, 2], "role": "teal", "fill": 0}
        elif base == "map-2" and n == 5:
            entry = {"accent": [3, 4], "role": "teal"}
        elif base == "map-pins" and n == 4:
            entry = {"accent": [0, 2], "role": "teal"}
        elif base == "map-book" and n == 8:
            entry = {"accent": [7], "role": "teal"}
        elif base == "map-route" and n == 5:
            entry = {"accent": [1, 2, 3, 4], "role": "teal"}
        elif base == "layers-intersect" and n == 2:
            entry = {"accent": [0], "role": "teal", "fill": 0}
        elif base == "layers-intersect-2" and n == 3:
            entry = {"accent": [2], "role": "teal"}
        elif base == "layers-difference" and n == 5:
            entry = {"accent": [1, 2, 3, 4], "role": "teal"}
        elif base == "layers-linked" and n == 2:
            entry = {"accent": [0], "role": "teal"}
        else:
            # Smallest meaningful element in teal
            cand = [i for i, m in enumerate(metrics) if m["len"] >= 0.5] or list(range(n))
            best = min(cand, key=lambda i: metrics[i]["len"])
            entry = {"accent": [best], "role": "teal"}
    else:
        # Rule 4: Smallest meaningful element (avoiding tiny .01 dots) becomes brass
        cand = [i for i, m in enumerate(metrics) if m["len"] >= 1.5]
        if not cand:
            cand = [i for i, m in enumerate(metrics) if m["len"] >= 0.5]
        if not cand:
            cand = list(range(n))
        best = min(cand, key=lambda i: metrics[i]["len"])
        entry = {"accent": [best], "role": "brass"}

    if rtl:
        entry["rtl"] = True
    return entry


def collect_svgs():
    out = []
    for root_dir, _, files in os.walk(ICON_DIR):
        for fn in sorted(files):
            if not fn.endswith(".svg"):
                continue
            rel = os.path.relpath(os.path.join(root_dir, fn), ICON_DIR).replace("\\", "/")[:-4]
            if rel == "placeholder":
                continue
            out.append((rel, os.path.join(root_dir, fn)))
    out.sort()
    return out


def main():
    existing = {}
    if os.path.exists(ROLES_PATH):
        with open(ROLES_PATH, encoding="utf-8") as f:
            existing = json.load(f)

    svgs = collect_svgs()
    roles = {}
    kept = 0
    for name, path in svgs:
        prev = existing.get(name)
        if isinstance(prev, dict) and prev.get("by_hand") is True:
            roles[name] = prev
            kept += 1
            continue
        with open(path, encoding="utf-8") as f:
            raw = f.read()
        roles[name] = propose_entry(name, raw)

    with open(ROLES_PATH, "w", encoding="utf-8") as f:
        json.dump(roles, f, indent=2, sort_keys=True, ensure_ascii=False)
        f.write("\n")

    n_brass = sum(1 for v in roles.values() if v.get("role") == "brass")
    n_teal = sum(1 for v in roles.values() if v.get("role") == "teal")
    n_ink = sum(1 for v in roles.values() if not v.get("role"))
    n_rtl = sum(1 for v in roles.values() if v.get("rtl"))
    print(f"Wrote {ROLES_PATH}: {len(roles)} icons "
          f"(brass={n_brass}, teal={n_teal}, ink={n_ink}, rtl={n_rtl}, kept_by_hand={kept})")


if __name__ == "__main__":
    main()
