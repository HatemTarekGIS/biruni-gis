"""Which styles suit a layer, from what its fields hold. Pure: plain profiles in, plain suggestions out.

Input comes from ``ui_kit.stats.field_profile`` (distinct, unique, numeric, nulls) and the snapshot's field list."""
import re
from dataclasses import dataclass

from ..map_studio.thematic import COUNT_WORDS, RATE_WORDS, TIME_WORDS

MAX_TYPES = 12
BIG_POINTS = 5000
LIMIT = 4
ID_NAME = re.compile(r"^(id|fid|gid|oid|pk|key|uid|uuid|guid|objectid|object_id|ogc_fid|globalid)$|(_id|_key|_uuid)$",
                     re.IGNORECASE)
TYPE_WORDS = ("type", "use", "class", "kind", "category", "cat", "status", "zone", "landuse", "land_use", "grade",
              "group", "nature", "نوع", "فئة", "تصنيف", "استخدام", "حالة", "صنف")


@dataclass(frozen=True)
class Suggestion:
    card: str          # "type", "color", "size", "heat", "cluster"
    field: str = ""
    n: int = 0         # number of types ("type"), features ("heat", "cluster")
    score: int = 0


def _has(name, words):
    low = name.lower()
    return any(w in low for w in words)


def id_like(name, info, nonnull):
    """Fields that name each feature: they never give a useful style."""
    if ID_NAME.search(name):
        return True
    return bool(info.get("unique")) and nonnull >= 3


def by_type_ok(kind, info, nonnull):
    d = info.get("distinct", 0)
    if kind not in ("text", "int", "bool") or not 2 <= d <= MAX_TYPES:
        return False
    if info.get("capped"):
        return False
    return True


def _type_score(name, kind, info):
    d = info["distinct"]
    score = 100 - abs(d - 6) * 3 + (10 if kind == "text" else 0)
    if _has(name, TYPE_WORDS):
        score += 15
    return score


def suggest(geometry, profile, fields, count):
    """[Suggestion] for a layer of ``geometry`` ("point", "line", "polygon"): at most four, best first.

    ``fields`` is the snapshot's [(name, kind, alias)], ``profile`` {name: {...}}, ``count`` the feature count."""
    out = []
    if geometry == "point" and count > BIG_POINTS:
        out.append(Suggestion("heat", "", count, 100))
        out.append(Suggestion("cluster", "", count, 95))
    types, numbers = [], []
    sampled = min(count, 20000)
    for name, kind, _alias in fields:
        info = profile.get(name)
        if not info or kind in ("date", "other"):
            continue
        nonnull = sampled - info.get("nulls", 0)
        if nonnull <= 0 or info.get("distinct", 0) < 2 or id_like(name, info, nonnull):
            continue
        if by_type_ok(kind, info, nonnull):
            types.append(Suggestion("type", name, info["distinct"], _type_score(name, kind, info)))
        elif kind in ("int", "float") and info.get("distinct", 0) > MAX_TYPES:
            if _has(name, TIME_WORDS):
                continue
            rate, counted = _has(name, RATE_WORDS), _has(name, COUNT_WORDS)
            if counted and geometry != "polygon" and not rate:
                numbers.append(Suggestion("size", name, 0, 60))
                numbers.append(Suggestion("color", name, 0, 20))
            else:
                numbers.append(Suggestion("color", name, 0, 50 if rate else 30 if not counted else 25))
                if geometry == "point":
                    numbers.append(Suggestion("size", name, 0, 15))
        elif kind in ("int", "float") and info.get("distinct", 0) >= 2:
            numbers.append(Suggestion("color", name, 0, 20))
    types.sort(key=lambda s: -s.score)
    numbers.sort(key=lambda s: -s.score)
    seen = set()
    for s in types[:2] + numbers:
        if (s.card, s.field) not in seen and s.score > 0:
            seen.add((s.card, s.field))
            out.append(s)
    return out[:LIMIT]


def fields_for(card, fields, profile=None):
    """The field names a card may use: types take text, whole numbers and yes/no fields, the others numbers."""
    wanted = ("text", "int", "bool") if card == "type" else ("int", "float")
    names = []
    for name, kind, _alias in fields:
        if kind not in wanted:
            continue
        info = (profile or {}).get(name)
        if card == "type" and info and info.get("unique") and info.get("distinct", 0) > MAX_TYPES * 4:
            continue
        names.append(name)
    return names
