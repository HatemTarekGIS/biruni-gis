"""The rule-based profiler of the dashboard designer: what is in a layer, in plain data, with no AI.

``profile_layer`` runs in a worker (``ui_kit.jobs``) over a ``sources.Snap``: one pass over the attributes, no geometry. It
returns plain data: per field its kind, how many different values, the commonest ones, the numbers' range and 90th
percentile, the months of a date. ``assign_roles`` then names the fields by what they are for (status, area, price, photo...),
from Arabic and English words and from the values. Columns that may hold personal data are never read and never get a role:
the caller passes them in ``personal`` (``pubmap.build.fields_of`` finds them on the main thread).
"""
import re
import time
from array import array
from collections import Counter

from qgis.core import NULL, Qgis, QgsFeatureRequest

MAX_FEATURES = 250_000
MAX_SECONDS = 3.0
MAX_FIELDS = 60
TOP = 14
CATEGORY_MAX = 15

# role -> words (whole words, or the start of a longer word of four letters or more; Arabic also inside a word)
ROLE_WORDS = {
    "status": ("status", "state", "stage", "progress", "phase_status", "حالة", "حاله", "مرحلة", "وضع", "انجاز", "إنجاز"),
    "zone": ("zone", "district", "region", "sector", "neighborhood", "neighbourhood", "block", "ward", "municipality",
             "area_name", "منطقة", "حي", "قطاع", "مخطط", "بلدية", "محافظة", "مدينة", "بلوك"),
    "category": ("type", "class", "kind", "category", "use", "land_use", "landuse", "usage", "نوع", "فئة", "تصنيف",
                 "استخدام", "استعمال", "صنف"),
    "area": ("area", "shape_area", "مساحة", "المساحة"),
    "length": ("length", "len", "shape_len", "طول", "الطول"),
    "price": ("price", "value", "cost", "amount", "total_price", "سعر", "قيمة", "تكلفة", "مبلغ", "ثمن"),
    "score": ("score", "rating", "rate", "نتيجة", "درجة", "تقييم"),
    "severity": ("severity", "priority", "risk", "level", "خطورة", "أولوية", "اولوية", "خطر"),
    "diameter": ("diameter", "dia", "dn", "قطر"),
    "material": ("material", "mat", "خامة", "مادة"),
    "condition": ("condition", "health", "integrity", "سلامة", "حالة_الأصل"),
    "photo": ("photo", "photos", "picture", "image", "img", "pic", "attachment", "صورة", "صور", "مرفق"),
    "surveyor": ("surveyor", "inspector", "engineer", "editor", "author", "user", "created_by", "by", "مساح", "مفتش",
                 "مهندس", "محرر", "مستخدم"),
    "date": ("date", "time", "created", "updated", "datetime", "timestamp", "تاريخ", "وقت"),
    "accuracy": ("accuracy", "rmse", "error", "precision", "hdop", "دقة"),
    "elevation": ("elevation", "elev", "height", "altitude", "cota", "منسوب", "ارتفاع"),
    "order": ("order", "grade", "rank", "class", "رتبة"),
    "reading": ("aqi", "ph", "temp", "temperature", "ndvi", "depth", "reading", "pm25", "pm10", "noise", "tds", "ec",
                "turbidity", "level", "قراءة", "حرارة", "عمق"),
    "station": ("station", "site", "sensor", "gauge", "محطة", "موقع", "حساس"),
    "label": ("name", "no", "number", "code", "label", "parcel", "plot", "اسم", "رقم", "كود", "رمز", "قطعة"),
    "install": ("install", "installed", "built", "construction", "commission", "تركيب", "إنشاء", "انشاء"),
}
DONE_WORDS = ("done", "complete", "completed", "finished", "approved", "closed", "resolved", "passed", "pass", "ok",
              "verified", "accepted", "منجز", "مكتمل", "تم", "معتمد", "مغلق", "ناجح", "مقبول", "منتهي", "مستلم")
SOLD_WORDS = ("sold", "مباع", "مباعة", "تم البيع", "محجوز نهائي", "مباعه")
AVAILABLE_WORDS = ("available", "free", "for sale", "open", "متاح", "متاحة", "للبيع", "شاغر")
BAD_WORDS = ("critical", "poor", "bad", "damaged", "failed", "severe", "high", "urgent", "حرج", "حرجة", "سيئ", "سيئة",
             "تالف", "متضرر", "خطير", "عالية", "عالي")
PICTURES = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff")
_AR = re.compile(r"[؀-ۿ]")


def _tokens(text):
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "")
    return [x for x in re.split(r"[\W_]+", t.lower()) if x]


def _phrase_tokens(word):
    return [x for x in re.split(r"[\W_]+", word.lower()) if x]


def hit(words, *texts):
    """True when one of the texts (a field name, its alias) holds one of the words."""
    for text in texts:
        toks = _tokens(text)
        if not toks:
            continue
        joined = "_".join(toks)
        for w in words:
            wt = _phrase_tokens(w)
            if len(wt) > 1:
                if "_".join(wt) in joined:
                    return True
                continue
            w = wt[0] if wt else ""
            if not w:
                continue
            for tk in toks + [t[2:] for t in toks if t.startswith("ال") and len(t) > 3]:
                if tk == w:
                    return True
                if len(w) >= 4 and not _AR.search(w) and tk.startswith(w):
                    return True
                if _AR.search(w) and len(w) >= 3 and w in tk:
                    return True
    return False


def is_null(v):
    return v is None or v == NULL


def text_of(v):
    if isinstance(v, str):
        return v.strip()
    if hasattr(v, "toString"):
        return v.toString("yyyy-MM-dd") if v.__class__.__name__ == "QDate" else v.toString("yyyy-MM-ddTHH:mm:ss")
    if isinstance(v, float):
        return f"{v:g}"
    return str(v)


# ---- the worker ---------------------------------------------------------------------------------------------------------
def profile_layer(args, feedback=None):
    """args: snap, personal=[], publishable=None, max_features, max_seconds
    -> plain data: {lid, name, geom, count, scanned, partial, personal, fields: [{name, alias, kind, ...}]}"""
    snap = args["snap"]
    personal = set(args.get("personal") or ())
    publishable = args.get("publishable")
    fields = [(n, k, a) for n, k, a in snap.fields if k != "other"]
    read = [(n, k, a) for n, k, a in fields if n not in personal][:MAX_FIELDS]
    names = [n for n, _k, _a in read]
    src_fields = snap.source.fields()
    idx = [src_fields.lookupField(n) for n in names]
    req = QgsFeatureRequest()
    req.setFlags(Qgis.FeatureRequestFlag.NoGeometry)
    req.setSubsetOfAttributes([i for i in idx if i >= 0])
    until = time.monotonic() + float(args.get("max_seconds", MAX_SECONDS))
    cap = int(args.get("max_features", MAX_FEATURES))
    cols = [[] for _ in names]
    n = 0
    partial = False
    for f in snap.source.getFeatures(req):
        n += 1
        if n % 1000 == 0:
            if (feedback is not None and feedback.isCanceled()) or time.monotonic() > until:
                partial = True
                break
        if n > cap:
            partial = True
            n -= 1
            break
        a = f.attributes()
        for c, i in zip(cols, idx):
            c.append(a[i] if 0 <= i < len(a) else None)
    out_fields = []
    for (name, kind, alias), col in zip(read, cols):
        out_fields.append(_column(name, kind, alias, col, publishable is None or name in publishable))
    for name, kind, alias in fields:
        if name in personal:
            out_fields.append({"name": name, "alias": alias or name, "kind": kind, "personal": True, "publishable": False})
    order = {nm: i for i, (nm, _k, _a) in enumerate(fields)}
    out_fields.sort(key=lambda f: order.get(f["name"], 999))
    prof = {"lid": snap.lid, "name": snap.name, "geom": snap.geometry_kind, "count": max(n, 0) if partial else n,
            "total": snap.count if snap.count >= 0 else snap.rows(feedback) if partial else n, "scanned": n, "partial": partial, "fields": out_fields}
    assign_roles(prof)
    return prof


def _column(name, kind, alias, col, publishable):
    nulls = sum(1 for v in col if is_null(v))
    base = {"name": name, "alias": alias or name, "kind": kind, "personal": False, "publishable": bool(publishable),
            "nulls": nulls, "n": len(col) - nulls}
    live = [v for v in col if not is_null(v)]
    if kind == "text":
        c = Counter(text_of(v) for v in live)
        c.pop("", None)
        base["distinct"] = len(c)
        base["unique"] = bool(c) and len(c) >= 0.98 * max(1, len(live))
        base["top"] = [[k, v] for k, v in c.most_common(TOP if len(c) > 200 else 200)]
        base["long"] = bool(live) and sum(len(text_of(v)) for v in live[:200]) / min(len(live), 200) > 60
        sample = [text_of(v).lower() for v in live[:60]]
        base["pics"] = (sum(1 for t in sample if t.endswith(PICTURES)) / len(sample)) if sample else 0.0
    elif kind in ("int", "float"):
        vals = array("d")
        for v in live:
            try:
                x = float(v)
            except (TypeError, ValueError):
                continue
            if x == x and x not in (float("inf"), float("-inf")):
                vals.append(x)
        base["n"] = len(vals)
        if vals:
            srt = sorted(vals)
            base.update(min=srt[0], max=srt[-1], sum=float(sum(vals)), mean=float(sum(vals)) / len(vals),
                        p90=srt[min(len(srt) - 1, int(0.9 * len(srt)))])
            if kind == "int":
                c = Counter(vals)
                base["distinct"] = len(c)
                base["unique"] = len(c) >= 0.98 * len(vals)
                base["top"] = [[f"{k:g}", v] for k, v in c.most_common(TOP)] if len(c) <= 30 else []
            else:
                base["distinct"] = len(set(vals)) if len(vals) <= 50_000 else len(vals)
                base["unique"] = False
    elif kind == "date":
        months = Counter()
        lo = hi = None
        for v in live:
            t = text_of(v)[:10]
            if len(t) < 10:
                continue
            months[t[:7]] += 1
            lo = t if lo is None or t < lo else lo
            hi = t if hi is None or t > hi else hi
        base.update(distinct=len(months), months=sorted(months.items())[-120:], lo=lo, hi=hi, unique=False)
    elif kind == "bool":
        c = Counter(bool(v) for v in live)
        base.update(distinct=len(c), unique=False, top=[[("true" if k else "false"), v] for k, v in c.most_common()])
    return base


# ---- naming the fields by what they are for ---------------------------------------------------------------------------
def by_name(profile, name):
    return next((f for f in profile["fields"] if f["name"] == name), None)


def usable(f):
    return not f.get("personal") and f.get("n", 0) > 0


def _numeric(f):
    return f["kind"] in ("int", "float") and f.get("n", 0) > 0


def _category_like(f, low=2, high=CATEGORY_MAX):
    return (usable(f) and f["kind"] in ("text", "int", "bool") and low <= f.get("distinct", 0) <= high
            and not f.get("unique") and not f.get("long"))


def _word_match(value, w):
    v = value.strip().lower()
    return v == w or v.startswith(w + " ") or (len(w) >= 4 and v.startswith(w))


def values_like(f, words):
    """[(value, count)] of a field's values that are one of ``words`` (or start with one), commonest first."""
    return [(value, n) for value, n in (f or {}).get("top") or [] if any(_word_match(value, w) for w in words)]


def done_value(f, words=DONE_WORDS):
    """The commonest value of a field that says 'done' (or the words given), or None."""
    got = values_like(f, words)
    return max(got, key=lambda x: x[1])[0] if got else None


def assign_roles(profile):
    """profile["roles"] = {role: field name}, profile["status"] = {"field", "done"} or None. Safe to call again."""
    roles, taken = {}, set()
    fields = [f for f in profile["fields"] if usable(f)]

    def claim(role, test, pool=None):
        for f in (pool if pool is not None else fields):
            if f["name"] in taken and role not in ("label",):
                continue
            if test(f) and hit(ROLE_WORDS[role], f["name"], f["alias"]):
                roles[role] = f["name"]
                taken.add(f["name"])
                return f
        return None

    claim("date", lambda f: f["kind"] == "date")
    claim("install", lambda f: f["kind"] == "date" and f["name"] != roles.get("date"))
    claim("photo", lambda f: f["kind"] == "text")
    if "photo" not in roles:       # a column whose values are picture files, whatever it is called
        for f in fields:
            if f["kind"] == "text" and f.get("pics", 0) >= 0.6 and f["name"] not in taken:
                roles["photo"] = f["name"]
                taken.add(f["name"])
                break
    claim("status", lambda f: f["kind"] in ("text", "int", "bool") and 2 <= f.get("distinct", 0) <= 12)
    if "status" not in roles:      # no word for it: a short list of values that says something is done
        for f in fields:
            if f["kind"] == "text" and 2 <= f.get("distinct", 0) <= 12 and f["name"] not in taken and done_value(f):
                roles["status"] = f["name"]
                taken.add(f["name"])
                break
    for role in ("area", "length", "price", "accuracy", "elevation"):
        claim(role, _numeric)
    claim("score", _numeric)
    claim("diameter", _numeric)
    claim("reading", _numeric)
    claim("severity", lambda f: _category_like(f, 2, 10))
    claim("condition", lambda f: _category_like(f, 2, 10))
    claim("material", lambda f: _category_like(f))
    claim("order", lambda f: _category_like(f, 2, 10))
    claim("zone", lambda f: _category_like(f, 2, 60) and f["kind"] == "text")
    claim("category", lambda f: _category_like(f))
    claim("station", lambda f: f["kind"] == "text" and not f.get("long") and 2 <= f.get("distinct", 0) <= 200)
    claim("surveyor", lambda f: f["kind"] == "text" and 2 <= f.get("distinct", 0) <= 200 and not f.get("unique"))
    claim("label", lambda f: f["kind"] in ("text", "int"))
    if "date" not in roles:        # a date field without a date word
        for f in fields:
            if f["kind"] == "date" and f["name"] not in taken:
                roles["date"] = f["name"]
                taken.add(f["name"])
                break
    profile["roles"] = roles
    st = by_name(profile, roles["status"]) if "status" in roles else None
    profile["status"] = {"field": roles["status"], "done": done_value(st)} if st else None
    return roles


def role(profile, name):
    return (profile.get("roles") or {}).get(name)


def best_category(profile, prefer=("zone", "category", "material", "condition", "severity", "order", "status"),
                  exclude=()):
    """A field to group by: a role from ``prefer``, else any short list of values. None when there is none."""
    for r in prefer:
        n = role(profile, r)
        f = by_name(profile, n) if n else None
        if n and n not in exclude and f and _category_like(f, 2, 60):
            return n
    cands = [f for f in profile["fields"] if f["name"] not in exclude and _category_like(f, 2, CATEGORY_MAX)
             and f["kind"] == "text"]
    cands.sort(key=lambda f: f.get("distinct", 99))
    return cands[0]["name"] if cands else None


def shown_columns(profile, n=5, first=("label", "status", "category", "zone", "area", "date", "price")):
    """Up to ``n`` publishable, non-personal fields for a table or a popup, the useful ones first."""
    out = []
    ok = {f["name"] for f in profile["fields"] if usable(f) and f.get("publishable", True) and f["kind"] != "other"
          and not f.get("long")}
    for r in first:
        nm = role(profile, r)
        if nm and nm in ok and nm not in out:
            out.append(nm)
    for f in profile["fields"]:
        if f["name"] in ok and f["name"] not in out and f["name"].lower() not in ("fid", "ogc_fid", "objectid"):
            out.append(f["name"])
    return out[:n]


def top_values(profile, name, n=8):
    f = by_name(profile, name)
    return [(v, c) for v, c in (f or {}).get("top") or []][:n]


def time_unit(profile, name):
    """day / week / month / year for a date field, by how long a time it covers."""
    f = by_name(profile, name)
    if not f or not f.get("lo") or not f.get("hi"):
        return "month"
    import datetime

    try:
        span = (datetime.date.fromisoformat(f["hi"]) - datetime.date.fromisoformat(f["lo"])).days
    except ValueError:
        return "month"
    return "day" if span <= 45 else "week" if span <= 200 else "month" if span <= 1500 else "year"


# ---- the shape of a polygon layer that can serve as the zones of a dashboard ------------------------------------------------
def zones_candidate(profiles, main):
    """The profile of a polygon layer (other than ``main``) fit to be its zones: fewer features, a name to show."""
    best = None
    for p in profiles:
        if p["lid"] == main["lid"] or p["geom"] != "polygon" or p["count"] <= 0:
            continue
        label = next((f for f in p["fields"] if usable(f) and f["kind"] == "text" and not f.get("long")
                      and f.get("distinct", 0) >= 1), None)
        if label is None:
            continue
        ratio = p["count"] / max(1, main["count"])
        if p["count"] > 2000 or (main["geom"] == "polygon" and ratio > 0.6):
            continue
        if best is None or p["count"] > best[0]["count"]:
            best = (p, label["name"])
    return best
