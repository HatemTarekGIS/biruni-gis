"""Eight ready dashboards the designer proposes from the fields it finds in the chosen layers, and the dashboard each one builds.

Everything here is plain rules over ``profiler`` data (no layer objects, no AI, no network): ``propose`` scores the eight and
gives each its real numbers for the proposal card; ``build`` makes the definition (SPEC.md section 1) of the one the user
picks. Whatever fields are missing, ``build`` still gives a valid dashboard: a card whose field is missing is replaced by a
simpler one (SPEC: the fallback column of the design). Conditions are written by ``select_ui.conditions``, never typed.
"""
import re

from ..i18n import tr
from ..select_ui.conditions import condition_expression
from ..select_ui.spec import Condition
from . import model
from . import profiler as pf

KEYS = ("progress", "parcels", "assets", "inspection", "sales", "control", "monitoring", "executive")
TITLES = {"progress": "Field progress", "parcels": "Parcels and areas", "assets": "Network assets",
          "inspection": "Inspections and violations", "sales": "Sales map", "control": "Survey control",
          "monitoring": "Environment and monitoring", "executive": "Executive summary"}
HINTS = {"progress": "How much of the work is done, and where", "parcels": "Parcels, areas and how land is used",
         "assets": "Pipes, cables, poles: how many, how long, in what state",
         "inspection": "Visits, results, violations and their pictures", "sales": "What is sold, what is left, and the value",
         "control": "Survey points: class, accuracy and checks", "monitoring": "Readings over time against a limit",
         "executive": "One page for any layer: counts, map and the main groups"}
LABELS = {"total": "Features", "done": "Done", "percent": "Complete", "parcels": "Parcels", "area_total": "Total area",
          "groups": "Groups", "assets": "Assets", "length_total": "Total length", "critical": "Need attention",
          "open": "Still open", "pass_rate": "Closed", "plots": "Plots", "available": "Available", "sold": "Sold",
          "sold_value": "Sold value", "points": "Points", "verified": "Verified", "accuracy": "Mean accuracy",
          "average": "Average", "highest": "Highest", "over": "Over the limit", "layers": "Layers", "photos": "Pictures"}
ROLE_NAMES = {"status": "status", "zone": "zone or district", "category": "type or class", "area": "area", "length": "length",
              "price": "price", "score": "score", "severity": "severity", "material": "material", "condition": "condition",
              "photo": "pictures", "surveyor": "surveyor", "date": "date", "accuracy": "accuracy", "elevation": "elevation",
              "order": "order or class", "reading": "reading", "station": "station", "label": "name or number"}
WANTS = {"progress": ("status", "zone", "date", "surveyor"), "parcels": ("area", "category", "zone", "status"),
         "assets": ("category", "condition", "length", "date"), "inspection": ("status", "severity", "date", "photo"),
         "sales": ("status", "price", "zone", "area"), "control": ("order", "accuracy", "elevation", "photo"),
         "monitoring": ("reading", "date", "station"), "executive": ()}
GEOMS = {"progress": ("point", "line", "polygon", "none"), "parcels": ("polygon",), "assets": ("line", "point"),
         "inspection": ("point", "polygon"), "sales": ("polygon",), "control": ("point",), "monitoring": ("point", "polygon"),
         "executive": ("point", "line", "polygon", "none")}
PALETTE = ("#0F6E8C", "#2E8B57", "#C77700", "#6A4C93", "#B23A48", "#2A7F9E", "#8A6D3B", "#4F6D7A")
GOOD, WARN, BAD = "#1E8E3E", "#C77700", "#C5221F"
ELIGIBLE = 40


# ---- small facts -----------------------------------------------------------------------------------------------------
def _kind(profile, name):
    f = pf.by_name(profile, name)
    return (f or {}).get("kind", "text")


def where(profile, field, op, values):
    """Expression text of 'field op values' for a field of the profile ('' when it cannot be written)."""
    return condition_expression(Condition(field, op, list(values)), _kind(profile, field))


def _unit_of(profile, field):
    f = pf.by_name(profile, field) or {}
    # whole words only: "متر" is a metre and not a square one, and "الكمية" (quantity) holds no kilometre
    words = [w for w in re.split(r"[^\w²]+|_", f"{f.get('name', '')} {f.get('alias', '')}".lower()) if w]
    if words:
        pairs = {f"{a} {b}" for a, b in zip(words, words[1:])}
        if ({"sq m", "متر مربع", "م مربع"} & pairs) or any(
                w in ("م2", "م²") or (w.endswith(("m2", "m²", "sqm")) and not w.endswith(("km2", "km²", "mm2", "cm2")))
                for w in words):
            return "m²"
        if any(w.endswith(("km2", "km²")) or w in ("كم2", "كم²") for w in words) or "كيلومتر مربع" in pairs:
            return "km²"
        for unit, latin, arabic in (("ha", ("ha", "hectare", "hectares"), ("هكتار", "بالهكتار")),
                                    ("mm", ("mm",), ("مليمتر", "ملليمتر", "ملم", "بالمليمتر")),
                                    ("cm", ("cm",), ("سنتيمتر", "سم", "بالسنتيمتر")),
                                    ("km", ("km",), ("كيلومتر", "كم", "بالكيلومتر")),
                                    ("m", ("m", "meter", "metre", "meters", "metres"), ("متر", "بالمتر", "م", "أمتار"))):
            if any(w in latin or w in arabic or (unit == "km" and w.endswith("km")) for w in words):
                return unit
    return ""


def _alias(profile, field):
    f = pf.by_name(profile, field)
    return (f or {}).get("alias") or field


def _sum(profile, field):
    return float((pf.by_name(profile, field) or {}).get("sum") or 0.0)


def _count_of(profile, field, values):
    top = {v: n for v, n in (pf.by_name(profile, field) or {}).get("top") or []}
    return sum(top.get(v, 0) for v in values)


# ---- building a definition -------------------------------------------------------------------------------------------
class Dash:
    """A definition being made: sources, widgets placed row by row on the 12-column grid."""

    def __init__(self, title):
        self.d = model.blank(title)
        self.y = 0
        self.n = 0
        self.nf = 0
        self.private = {}

    def src(self, profile, flt=""):
        sources = self.d["sources"]
        for sid, s in sources.items():
            if s["layer"] == profile["lid"] and (s.get("filter") or "") == flt:
                return sid
        sid = f"s{len(sources) + 1}"
        sources[sid] = {"layer": profile["lid"], "filter": flt}
        pers = [f["name"] for f in profile["fields"] if f.get("personal")]
        if pers:
            self.private[sid] = pers
        return sid

    def widget(self, kind, title, profile=None, w=3, h=2, measure=None, group=None, style=None, options=None):
        self.n += 1
        st = {"color": PALETTE[(self.n - 1) % len(PALETTE)], "icon": "", "unit": "", "decimals": 0, "target": None,
              "thresholds": []}
        st.update(style or {})
        wd = {"id": f"w{self.n}", "type": kind, "title": title, "x": 0, "y": 0, "w": w, "h": h,
              "source": self.src(profile) if profile is not None and kind in model.NEEDS_SOURCE else None,
              "measure": measure, "group": group, "style": st, "options": dict(options or {})}
        self.d["widgets"].append(wd)
        return wd

    def row(self, *ws, fill=True):
        """Put the widgets side by side on a new row, all as tall as the tallest. With ``fill`` they share the 12 columns
        in the proportion of their widths (the last takes the rest)."""
        ws = [w for w in ws if w is not None]
        if not ws:
            return
        total = sum(w["w"] for w in ws)
        if fill and total != 12:
            for w in ws:
                w["w"] = max(1, int(w["w"] * 12 / total))
            ws[-1]["w"] = max(1, 12 - sum(w["w"] for w in ws[:-1]))
        height = max(w["h"] for w in ws)
        x = 0
        for w in ws:
            w["x"], w["y"], w["h"] = x, self.y, height
            x += w["w"]
        self.y += height

    def at(self, w, x, y):
        w["x"], w["y"] = x, y
        self.y = max(self.y, y + w["h"])
        return w

    def filter(self, profile, field, label=None):
        self.nf += 1
        fid = f"f{self.nf}"
        self.d["filters"].append({"id": fid, "source": self.src(profile), "field": field,
                                  "label": label or _alias(profile, field)})
        return self.widget("filter", label or _alias(profile, field), None, w=4, h=1, options={"filter": fid})

    def done(self, key, meta):
        self.d["private"] = self.private
        self.d["design"] = meta
        return self.d


def _m(op="count", field=None, cond=""):
    return {"op": op, "field": field, "where": cond}


def kpi(D, title, P, measure=None, w=3, h=2, **style):
    return D.widget("kpi", title, P, w=w, h=h, measure=measure or _m(), style=style)


def gauge_percent(D, title, P, num_where, den_where="", w=4, h=3):
    m = {"op": "ratio", "field": None, "where": num_where, "scale": 100, "denominator": _m("count", None, den_where)}
    return D.widget("gauge", title, P, w=w, h=h, measure=m,
                    style={"unit": "%", "min": 0, "max": 100, "decimals": 0, "color": GOOD,
                           "thresholds": [{"at": 50, "color": BAD}, {"at": 80, "color": WARN}]})


def bars(D, title, P, field, measure=None, top=10, w=6, h=4, **style):
    return D.widget("bar", title, P, w=w, h=h, measure=measure or _m(), group={"field": field, "top": top}, style=style)


def donut(D, title, P, field, top=8, w=5, h=6, **style):
    return D.widget("pie", title, P, w=w, h=h, measure=_m(), group={"field": field, "top": top}, style=style)


def over_time(D, title, P, field, measure=None, w=6, h=4, kind="line", **style):
    return D.widget(kind, title, P, w=w, h=h, measure=measure or _m(),
                    group={"field": field, "time": pf.time_unit(P, field)}, style=style)


def table(D, title, P, fields=None, limit=50, w=12, h=4):
    return D.widget("table", title, P, w=w, h=h, options={"fields": fields or pf.shown_columns(P, 6), "limit": limit})


def leaderboard(D, title, P, field, measure=None, w=6, h=4):
    return D.widget("leaderboard", title, P, w=w, h=h, measure=measure or _m(), group={"field": field, "top": 8})


def photo_strip(D, P, field, w=12, h=3):
    opts = {"field": field, "limit": 24, "link": True}
    label = pf.role(P, "label")
    if label:
        opts["label"] = label
    return D.widget("photos", tr("Pictures"), P, w=w, h=h, options=opts)


def map_card(D, title, P, style_field=None, numeric=None, zones=None, w=7, h=6, extra=()):
    """A map of the layer over the project's basemap: coloured by a field's values, or by shades of a number, or as the
    layer is styled; the zones' outlines under it when there are zones."""
    popup = pf.shown_columns(P, 5)
    label = pf.role(P, "label")
    entry = {"source": D.src(P), "name": P["name"], "style": {"kind": "layer"},
             "label": label if label and P["count"] <= 400 else None, "popup": popup}
    if style_field:
        entry["style"] = {"kind": "categories", "field": style_field}
    elif numeric:
        entry["style"] = {"kind": "graduated", "field": numeric, "classes": 5}
    layers = [entry]
    for Q in extra:
        layers.append({"source": D.src(Q), "name": Q["name"], "style": {"kind": "layer"}, "label": None,
                       "popup": pf.shown_columns(Q, 5)})
    if zones is not None:
        Z, zlabel = zones
        layers.insert(0, {"source": D.src(Z), "name": Z["name"],
                          "style": {"kind": "single", "color": "#9AA5B1", "opacity": 0.08, "outline": "#5C6B7A", "width": 1.5},
                          "label": zlabel, "popup": [zlabel] if zlabel else []})
    return D.widget("map", title, P, w=w, h=h, options={"layers": layers, "basemap": "project"})


# ---- the context a template is built from ---------------------------------------------------------------------------------
class Ctx:
    def __init__(self, profiles, main_lid, zones_lid=None):
        self.profiles = list(profiles)
        self.P = next(p for p in self.profiles if p["lid"] == main_lid)
        self.Z = next((p for p in self.profiles if p["lid"] == zones_lid), None) if zones_lid else None
        self.zlabel = None
        if self.Z is not None:
            self.zlabel = next((f["name"] for f in self.Z["fields"] if pf.usable(f) and f["kind"] == "text"
                                and not f.get("long")), None)
            if self.zlabel is None or self.Z["lid"] == self.P["lid"]:
                self.Z = None

    def zones(self):
        return (self.Z, self.zlabel) if self.Z is not None else None

    def others(self):
        return [p for p in self.profiles if p["lid"] != self.P["lid"] and (self.Z is None or p["lid"] != self.Z["lid"])]


def _status(P):
    st = P.get("status")
    return (st["field"], st["done"]) if st else (None, None)


# ---- the eight builders ---------------------------------------------------------------------------------------------------
def build_progress(C):
    P = C.P
    D = Dash(tr(TITLES["progress"]))
    st, done = _status(P)
    zone = pf.role(P, "zone")
    cat = zone or pf.best_category(P, exclude={st} if st else ())
    if zone:
        D.row(D.filter(P, zone), D.filter(P, st) if st else None, fill=False)
    elif st:
        D.row(D.filter(P, st), fill=False)
    top = pf.top_values(P, st, 1) if st else []
    cards = [kpi(D, tr("All features"), P, icon="flag")]
    if st and done is not None:
        cond = where(P, st, "is", [done])
        cards += [kpi(D, tr("Done"), P, _m("count", None, cond), icon="check", color=GOOD),
                  kpi(D, tr("Remaining"), P, _m("count", None, where(P, st, "is_not", [done])), icon="clock", color=WARN)]
        cards.append(gauge_percent(D, tr("Percent done"), P, cond, w=3, h=3))
    elif st and top:
        cards.append(kpi(D, tr("Status: {value}").format(value=top[0][0]), P,
                         _m("count", None, where(P, st, "is", [top[0][0]])), icon="check"))
    D.row(*cards)
    right = donut(D, tr("By {field}").format(field=_alias(P, st)), P, st, w=5, h=6) if st else (
        donut(D, tr("By {field}").format(field=_alias(P, cat)), P, cat, w=5, h=6) if cat else None)
    D.row(map_card(D, tr("Map"), P, style_field=st or cat, zones=C.zones(), w=7, h=6), right)
    date = pf.role(P, "date")
    who = pf.role(P, "surveyor")
    if C.Z is not None and st and done is not None:
        prog = D.widget("progress", tr("Progress by zone"), P, w=6, h=4, group={"zones": C.Z["lid"], "label": C.zlabel},
                        options={"done": where(P, st, "is", [done])})
        left = prog
    elif cat:
        left = bars(D, tr("By {field}").format(field=_alias(P, cat)), P, cat, w=6, h=4)
    else:
        left = None
    if date:
        second = over_time(D, tr("Over time"), P, date, w=6, h=4)
    elif who:
        second = leaderboard(D, tr("Most active"), P, who, w=6, h=4)
    else:
        second = table(D, tr("Features"), P, w=6, h=4)
    D.row(left, second)
    return D


def build_parcels(C):
    P = C.P
    D = Dash(tr(TITLES["parcels"]))
    area = pf.role(P, "area")
    zone = pf.role(P, "zone")
    use = pf.role(P, "category") or zone or pf.best_category(P)
    district = zone or use
    if district:
        D.row(D.filter(P, district), fill=False)
    unit = _unit_of(P, area) if area else ""
    ks = [kpi(D, tr("Parcels"), P, icon="parcel", w=4)]
    if area:
        ks.append(kpi(D, tr("Total area"), P, _m("sum", area), icon="ruler", unit=unit, w=4))
        ks.append(kpi(D, tr("Average area"), P, _m("avg", area), icon="chart", unit=unit, decimals=1, w=4))
    D.row(*ks)
    right = donut(D, tr("Share by {field}").format(field=_alias(P, use)), P, use, w=5, h=6) if use else None
    D.row(map_card(D, tr("Map"), P, style_field=use, numeric=None if use else area, zones=C.zones(), w=7, h=6), right)
    if district:
        by = bars(D, (tr("Area by {field}") if area else tr("Parcels by {field}")).format(field=_alias(P, district)), P,
                  district, _m("sum", area) if area else _m(), w=6, h=4, unit=unit)
    else:
        by = None
    D.row(by, table(D, tr("Parcels"), P, pf.shown_columns(P, 5), 50, w=6, h=4))
    return D


def build_assets(C):
    P = C.P
    D = Dash(tr(TITLES["assets"]))
    typ = pf.role(P, "material") or pf.role(P, "category") or pf.best_category(P, prefer=("category", "material", "zone"))
    cond = pf.role(P, "condition") or pf.role(P, "severity") or (_status(P)[0])
    length = pf.role(P, "length")
    date = pf.role(P, "install") or pf.role(P, "date")
    if typ:
        D.row(D.filter(P, typ), fill=False)
    ks = [kpi(D, tr("Assets"), P, icon="pin", w=4)]
    if length:
        ks.append(kpi(D, tr("Total length"), P, _m("sum", length), icon="ruler", unit=_unit_of(P, length) or "m", w=4))
    bad = pf.values_like(pf.by_name(P, cond), pf.BAD_WORDS) if cond else []
    if bad:
        ks.append(kpi(D, tr("Need attention"), P, _m("count", None, where(P, cond, "one_of", [v for v, _n in bad])),
                      icon="alert", color=BAD, w=4))
    D.row(*ks)
    key = cond or typ
    right = donut(D, tr("By {field}").format(field=_alias(P, cond or typ)), P, cond or typ, w=5, h=6) if key else None
    D.row(map_card(D, tr("Map"), P, style_field=key, zones=C.zones(), w=7, h=6), right)
    by = None
    if typ:
        by = bars(D, (tr("Length by {field}") if length else tr("Assets by {field}")).format(field=_alias(P, typ)), P, typ,
                  _m("sum", length) if length else _m(), w=6, h=4)
    second = (over_time(D, tr("Installed over time"), P, date, w=6, h=4, kind="area") if date
              else table(D, tr("Assets"), P, w=6, h=4))
    D.row(by, second)
    return D


def build_inspection(C):
    P = C.P
    D = Dash(tr(TITLES["inspection"]))
    st, done = _status(P)
    sev = pf.role(P, "severity") or pf.role(P, "category") or pf.best_category(P, exclude={st} if st else ())
    date = pf.role(P, "date")
    photo = pf.role(P, "photo")
    score = pf.role(P, "score")
    who = pf.role(P, "surveyor")
    fl = [D.filter(P, sev)] if sev else []
    if st and st != sev:
        fl.append(D.filter(P, st))
    D.row(*fl, fill=False)
    ks = [kpi(D, tr("Inspections"), P, icon="flag", w=3)]
    if st and done is not None:
        ks.append(kpi(D, tr("Still open"), P, _m("count", None, where(P, st, "is_not", [done])), icon="alert", color=WARN, w=3))
        ks.append(kpi(D, tr("Closed"), P, _m("count", None, where(P, st, "is", [done])), icon="check", color=GOOD, w=3))
    if score:
        f = pf.by_name(P, score)
        g = D.widget("gauge", tr("Average score"), P, w=3, h=3, measure=_m("avg", score),
                     style={"min": 0, "max": float(f.get("max") or 100), "decimals": 1, "color": GOOD})
        ks.append(g)
    elif st and done is not None:
        ks.append(gauge_percent(D, tr("Closed share"), P, where(P, st, "is", [done]), w=3, h=3))
    D.row(*ks)
    group = sev or st
    right = bars(D, tr("By {field}").format(field=_alias(P, group)), P, group, w=5, h=6) if group else None
    D.row(map_card(D, tr("Map"), P, style_field=sev or st, zones=C.zones(), w=7, h=6), right)
    if date:
        second = over_time(D, tr("Inspections over time"), P, date, w=6, h=4)
    elif who:
        second = leaderboard(D, tr("Most active"), P, who, w=6, h=4)
    else:
        second = None
    D.row(table(D, tr("Latest inspections"), P, pf.shown_columns(P, 5), 50, w=6 if second else 12, h=4), second)
    if photo:
        D.row(photo_strip(D, P, photo))
    return D


def build_sales(C):
    P = C.P
    D = Dash(tr(TITLES["sales"]))
    st, _done = _status(P)
    price = pf.role(P, "price")
    area = pf.role(P, "area")
    block = pf.role(P, "zone") or pf.role(P, "category") or pf.best_category(P, exclude={st} if st else ())
    sold = [v for v, _n in pf.values_like(pf.by_name(P, st), pf.SOLD_WORDS)] if st else []
    avail = [v for v, _n in pf.values_like(pf.by_name(P, st), pf.AVAILABLE_WORDS)] if st else []
    fl = [D.filter(P, st)] if st else []
    if block:
        fl.append(D.filter(P, block))
    D.row(*fl, fill=False)
    ks = [kpi(D, tr("Plots"), P, icon="parcel", w=3)]
    if avail:
        ks.append(kpi(D, tr("Available"), P, _m("count", None, where(P, st, "one_of", avail)), icon="home", color=GOOD, w=3))
    if sold and price:
        ks.append(kpi(D, tr("Sold value"), P, _m("sum", price, where(P, st, "one_of", sold)), icon="money",
                      unit=_unit_of(P, price), w=3))
    elif sold:
        ks.append(kpi(D, tr("Sold"), P, _m("count", None, where(P, st, "one_of", sold)), icon="check", w=3))
    if sold:
        ks.append(gauge_percent(D, tr("Percent sold"), P, where(P, st, "one_of", sold), w=3, h=3))
    D.row(*ks)
    right = donut(D, tr("By {field}").format(field=_alias(P, st)), P, st, w=5, h=6) if st else None
    D.row(map_card(D, tr("Map"), P, style_field=st or block, numeric=None if (st or block) else (price or area),
                   zones=C.zones(), w=7, h=6), right)
    measure_f = price or area
    by = None
    if block:
        by = bars(D, (tr("Value by {field}") if price else tr("Area by {field}") if area else tr("Plots by {field}"))
                  .format(field=_alias(P, block)), P, block, _m("sum", measure_f) if measure_f else _m(), w=6, h=4)
    D.row(by, table(D, tr("Plots"), P, pf.shown_columns(P, 5), 50, w=6 if by else 12, h=4))
    return D


def build_control(C):
    P = C.P
    D = Dash(tr(TITLES["control"]))
    st, done = _status(P)
    order = pf.role(P, "order") or pf.role(P, "category") or pf.best_category(P, exclude={st} if st else ())
    acc = pf.role(P, "accuracy")
    elev = pf.role(P, "elevation")
    photo = pf.role(P, "photo")
    ks = [kpi(D, tr("Points"), P, icon="pin", w=3)]
    if st and done is not None:
        ks.append(kpi(D, tr("Verified"), P, _m("count", None, where(P, st, "is", [done])), icon="check", color=GOOD, w=3))
    if acc:
        ks.append(kpi(D, tr("Mean accuracy"), P, _m("avg", acc), icon="ruler", decimals=3, unit=_unit_of(P, acc), w=3))
    elif elev:
        ks.append(kpi(D, tr("Lowest elevation"), P, _m("min", elev), icon="chart", decimals=1, w=3))
        ks.append(kpi(D, tr("Highest elevation"), P, _m("max", elev), icon="chart", decimals=1, w=3))
    D.row(*ks)
    right = bars(D, tr("Count by {field}").format(field=_alias(P, order)), P, order, w=5, h=6) if order else None
    D.row(map_card(D, tr("Map"), P, style_field=order or st, zones=C.zones(), w=7, h=6), right)
    g = gauge_percent(D, tr("Percent verified"), P, where(P, st, "is", [done]), w=4, h=4) if (st and done is not None) else None
    cols = [c for c in (pf.role(P, "label"), order, elev, st) if c]
    cols = list(dict.fromkeys(cols + pf.shown_columns(P, 5)))[:5]
    D.row(g, table(D, tr("Control points"), P, cols, 50, w=8 if g else 12, h=4))
    if photo:
        D.row(photo_strip(D, P, photo))
    return D


def _reading(P):
    r = pf.role(P, "reading")
    if r:
        return r
    skip = {pf.role(P, x) for x in ("area", "length", "price", "accuracy", "elevation", "score", "diameter") if pf.role(P, x)}
    return next((f["name"] for f in P["fields"] if pf._numeric(f) and pf.usable(f) and f["name"] not in skip
                 and not f.get("unique")), None)


def build_monitoring(C):
    P = C.P
    D = Dash(tr(TITLES["monitoring"]))
    rd = _reading(P)
    date = pf.role(P, "date")
    station = pf.role(P, "station") or pf.role(P, "zone") or pf.best_category(P)
    f = pf.by_name(P, rd) if rd else None
    limit = round(float(f["p90"]), 4) if f and f.get("p90") is not None else None
    if station:
        D.row(D.filter(P, station), fill=False)
    ks = []
    if rd:
        ks.append(kpi(D, tr("Average"), P, _m("avg", rd), icon="chart", decimals=2, w=3))
        ks.append(kpi(D, tr("Highest reading"), P, _m("max", rd), icon="alert", decimals=2, w=3))
        if limit is not None:
            # the mark comes from the data (its 90th percentile), so it is never called a limit
            ks.append(kpi(D, tr("In the top 10%"), P, _m("count", None, where(P, rd, "gt", [limit])), icon="alert",
                          color=BAD, w=3))
            g = D.widget("gauge", tr("Average against the top 10% mark"), P, w=3, h=3, measure=_m("avg", rd),
                         style={"min": 0, "max": limit, "decimals": 2, "color": GOOD, "invert": True,
                                "thresholds": [{"at": round(limit * 0.8, 4), "color": WARN}, {"at": limit, "color": BAD}]})
            ks.append(g)
    else:
        ks.append(kpi(D, tr("Features"), P, icon="flag", w=3))
    D.row(*ks)
    right = None
    if date and rd:
        right = over_time(D, tr("Reading over time"), P, date, _m("avg", rd), w=5, h=6, decimals=2)
    elif rd and station:
        right = bars(D, tr("Average by {field}").format(field=_alias(P, station)), P, station, _m("avg", rd), w=5, h=6,
                     decimals=2)
    D.row(map_card(D, tr("Map"), P, numeric=rd, style_field=None if rd else station, zones=C.zones(), w=7, h=6), right)
    by = bars(D, tr("Average by {field}").format(field=_alias(P, station)), P, station, _m("avg", rd) if rd else _m(),
              w=6, h=4, decimals=2) if station else None
    D.row(by, table(D, tr("Readings"), P, pf.shown_columns(P, 5), 50, w=6 if by else 12, h=4))
    return D


def build_executive(C):
    P = C.P
    D = Dash(tr(TITLES["executive"]))
    t = D.widget("text", "", None, w=12, h=1, options={"text": "**" + tr(TITLES["executive"]) + "**  ·  " + P["name"]})
    D.row(t)
    ks = [kpi(D, tr("Features"), P, icon="flag", w=3)]
    for Q in C.profiles[:4]:
        if Q["lid"] != P["lid"] and len(ks) < 3:
            ks.append(kpi(D, Q["name"], Q, icon="pin", w=3))
    for r, label, op, ico in (("area", tr("Total area"), "sum", "ruler"), ("price", tr("Total value"), "sum", "money"),
                              ("length", tr("Total length"), "sum", "ruler"), ("score", tr("Average score"), "avg", "chart")):
        fld = pf.role(P, r)
        if fld and len(ks) < 4:
            ks.append(kpi(D, label, P, _m(op, fld), icon=ico, unit=_unit_of(P, fld), decimals=1 if op == "avg" else 0, w=3))
    if len(ks) < 4:
        cat = pf.best_category(P)
        if cat:
            ks.append(kpi(D, tr("Different {field}").format(field=_alias(P, cat)), P, _m("distinct", cat), icon="chart", w=3))
    D.row(*ks)
    cat = pf.best_category(P)
    m = map_card(D, tr("Map"), P, style_field=cat, zones=C.zones(), w=8, h=8, extra=C.others()[:2])
    if cat:
        top = D.y
        D.at(m, 0, top)
        D.at(bars(D, tr("By {field}").format(field=_alias(P, cat)), P, cat, w=4, h=4), 8, top)
        D.at(donut(D, tr("Share by {field}").format(field=_alias(P, cat)), P, cat, w=4, h=4), 8, top + 4)
    else:
        D.row(m)
    D.row(table(D, tr("Summary"), P, pf.shown_columns(P, 6), 10, w=12, h=4))
    return D


BUILDERS = {"progress": build_progress, "parcels": build_parcels, "assets": build_assets, "inspection": build_inspection,
            "sales": build_sales, "control": build_control, "monitoring": build_monitoring, "executive": build_executive}


def build(key, profiles, main_lid, zones_lid=None):
    """The definition of template ``key`` over the chosen layers. Always valid; a missing field means a simpler card."""
    C = Ctx(profiles, main_lid, zones_lid)
    D = BUILDERS[key](C)
    return D.done(key, {"template": key, "layers": [p["lid"] for p in C.profiles], "zones": C.Z["lid"] if C.Z else None})


def blank(profiles, title=""):
    """An empty dashboard (the 'start empty' choice) that already knows the chosen layers' personal columns."""
    D = Dash(title or tr("Dashboard"))
    return D.done("blank", {"template": "blank", "layers": [p["lid"] for p in profiles], "zones": None})


def refresh_private(d, profiles):
    """d["private"]: for each source, the personal fields of its layer (call after the sources change)."""
    by = {p["lid"]: p for p in profiles}
    out = {}
    for sid, s in (d.get("sources") or {}).items():
        p = by.get(s.get("layer"))
        pers = [f["name"] for f in (p or {}).get("fields", ()) if f.get("personal")]
        if pers:
            out[sid] = pers
    d["private"] = out
    return d


# ---- scoring and the numbers on a proposal card ---------------------------------------------------------------------------
def _has(P, *roles):
    return sum(1 for r in roles if pf.role(P, r))


def score(key, C):
    """0..100: how well the layer fits the template."""
    P = C.P
    g = P["geom"]
    if key == "executive":
        return 25 + (6 if len(C.profiles) > 1 else 0)
    fit = g in GEOMS[key]
    st, done = _status(P)
    if key == "progress":
        return 8 if not st else 52 + (16 if done is not None else 0) + (10 if C.Z else 0) + (8 if pf.role(P, "date") else 0) + (
            4 if pf.role(P, "surveyor") else 0) + (4 if pf.role(P, "zone") else 0)
    if key == "parcels":
        return (30 if fit else 6) + (24 if pf.role(P, "area") else 0) + (16 if pf.role(P, "category") or pf.role(P, "zone") else 0) + (
            8 if st else 0) + (6 if pf.role(P, "label") else 0)
    if key == "assets":
        name_hit = pf.hit(("pipe", "pipes", "cable", "pole", "main", "network", "valve", "manhole", "road", "أنبوب", "شبكة", "خط",
                           "كابل", "عمود"), P["name"])
        return (24 if fit else 4) + (14 if pf.role(P, "material") or pf.role(P, "category") else 0) + (
            14 if pf.role(P, "condition") else 0) + (12 if pf.role(P, "length") else 0) + (6 if pf.role(P, "install") else 0) + (
            12 if name_hit else 0) + (8 if g == "line" else 0)
    if key == "inspection":
        name_hit = pf.hit(("inspection", "inspections", "violation", "visit", "survey", "تفتيش", "معاينة", "مخالفة", "زيارة"),
                          P["name"])
        return (18 if fit else 4) + (20 if st else 0) + (10 if pf.role(P, "severity") or pf.role(P, "category") else 0) + (
            10 if pf.role(P, "date") else 0) + (16 if pf.role(P, "photo") else 0) + (6 if pf.role(P, "score") else 0) + (
            12 if name_hit else 0)
    if key == "sales":
        sold = bool(st and pf.values_like(pf.by_name(P, st), pf.SOLD_WORDS))
        return (16 if fit else 2) + (30 if sold else 0) + (22 if pf.role(P, "price") else 0) + (6 if pf.role(P, "area") else 0) + (
            6 if pf.role(P, "zone") else 0)
    if key == "control":
        name_hit = pf.hit(("control", "benchmark", "gcp", "survey", "station", "نقطة", "ضبط", "مساحي"), P["name"])
        return (16 if fit else 2) + (16 if pf.role(P, "order") else 0) + (22 if pf.role(P, "accuracy") else 0) + (
            10 if pf.role(P, "elevation") else 0) + (6 if st else 0) + (8 if pf.role(P, "photo") else 0) + (
            14 if name_hit else 0)
    if key == "monitoring":
        r = pf.role(P, "reading")
        return (10 if fit else 2) + (46 if r else 0) + (16 if pf.role(P, "date") else 0) + (10 if pf.role(P, "station") else 0)
    return 0


def _top_items(P, field, n=6):
    return [[v, c] for v, c in pf.top_values(P, field, n)]


def preview(key, C):
    """The three numbers and the small picture of a proposal card, from the profile (plain data)."""
    P = C.P
    n = P["count"]
    st, done = _status(P)
    nums, mini = [], None
    if key == "progress":
        nums = [("total", n, "count")]
        if st and done is not None:
            d = _count_of(P, st, [done])
            nums += [("done", d, "count"), ("percent", 100.0 * d / max(1, n), "percent")]
        elif st:
            nums.append(("groups", pf.by_name(P, st).get("distinct", 0), "count"))
        mini = {"kind": "donut", "items": _top_items(P, st)} if st else None
    elif key == "parcels":
        area = pf.role(P, "area")
        cat = pf.role(P, "category") or pf.role(P, "zone") or pf.best_category(P)
        nums = [("parcels", n, "count")]
        if area:
            nums.append(("area_total", _sum(P, area), "number"))
        if cat:
            nums.append(("groups", pf.by_name(P, cat).get("distinct", 0), "count"))
        mini = {"kind": "bars", "items": _top_items(P, cat)} if cat else None
    elif key == "assets":
        length = pf.role(P, "length")
        cond = pf.role(P, "condition") or pf.role(P, "severity") or st
        bad = pf.values_like(pf.by_name(P, cond), pf.BAD_WORDS) if cond else []
        nums = [("assets", n, "count")]
        if length:
            nums.append(("length_total", _sum(P, length), "number"))
        if bad:
            nums.append(("critical", sum(c for _v, c in bad), "count"))
        typ = pf.role(P, "material") or pf.role(P, "category") or pf.best_category(P)
        mini = {"kind": "bars", "items": _top_items(P, cond or typ)} if (cond or typ) else None
    elif key == "inspection":
        nums = [("total", n, "count")]
        if st and done is not None:
            d = _count_of(P, st, [done])
            nums += [("open", n - d, "count"), ("pass_rate", 100.0 * d / max(1, n), "percent")]
        sev = pf.role(P, "severity") or pf.role(P, "category") or pf.best_category(P)
        mini = {"kind": "bars", "items": _top_items(P, sev or st)} if (sev or st) else None
    elif key == "sales":
        price = pf.role(P, "price")
        sold = [v for v, _c in pf.values_like(pf.by_name(P, st), pf.SOLD_WORDS)] if st else []
        avail = [v for v, _c in pf.values_like(pf.by_name(P, st), pf.AVAILABLE_WORDS)] if st else []
        nums = [("plots", n, "count")]
        if avail:
            nums.append(("available", _count_of(P, st, avail), "count"))
        if sold and price:
            f = pf.by_name(P, price)
            nums.append(("sold_value", f.get("mean", 0) * _count_of(P, st, sold), "number"))
        elif sold:
            nums.append(("sold", _count_of(P, st, sold), "count"))
        mini = {"kind": "donut", "items": _top_items(P, st)} if st else None
    elif key == "control":
        acc = pf.role(P, "accuracy")
        nums = [("points", n, "count")]
        if st and done is not None:
            nums.append(("verified", _count_of(P, st, [done]), "count"))
        if acc:
            nums.append(("accuracy", (pf.by_name(P, acc) or {}).get("mean", 0.0), "number3"))
        order = pf.role(P, "order") or pf.role(P, "category") or pf.best_category(P)
        mini = {"kind": "bars", "items": _top_items(P, order)} if order else None
    elif key == "monitoring":
        rd = _reading(P)
        f = pf.by_name(P, rd) if rd else None
        nums = [("total", n, "count")]
        if f:
            nums = [("average", f.get("mean", 0.0), "number"), ("highest", f.get("max", 0.0), "number")]
        date = pf.role(P, "date")
        df = pf.by_name(P, date) if date else None
        mini = ({"kind": "line", "items": [[m, c] for m, c in (df.get("months") or [])[-24:]]} if df else
                ({"kind": "bars", "items": _top_items(P, pf.best_category(P))} if pf.best_category(P) else None))
    else:
        nums = [("total", n, "count"), ("layers", len(C.profiles), "count")]
        cat = pf.best_category(P)
        mini = {"kind": "bars", "items": _top_items(P, cat)} if cat else {"kind": "bars", "items": [
            [p["name"], p["count"]] for p in C.profiles[:5]]}
    uses = []
    for r in WANTS[key]:
        nm = pf.role(P, r)
        if nm:
            uses.append(_alias(P, nm))
    if key == "progress" and C.Z is not None:
        uses.append(C.Z["name"])
    miss = [r for r in WANTS[key] if not pf.role(P, r)]
    return {"numbers": [{"key": k, "value": v, "fmt": f} for k, v, f in nums[:3]], "mini": mini, "uses": uses, "missing": miss}


def propose(profiles, zones_lid=None):
    """Every template scored over the best of the chosen layers, best first.
    -> [{key, layer, zones, score, eligible, numbers, mini, uses, missing, widgets}]"""
    out = []
    for key in KEYS:
        best = None
        for p in profiles:
            z = zones_lid if zones_lid and zones_lid != p["lid"] else None
            if z is None:
                cand = pf.zones_candidate(profiles, p)
                z = cand[0]["lid"] if cand else None
            C = Ctx(profiles, p["lid"], z)
            s = score(key, C)
            if best is None or s > best[0]:
                best = (s, C)
        s, C = best
        pv = preview(key, C)
        out.append({"key": key, "layer": C.P["lid"], "layer_name": C.P["name"], "zones": C.Z["lid"] if C.Z else None,
                    "score": int(s), "eligible": s >= ELIGIBLE, **pv})
    order = {k: i for i, k in enumerate(KEYS)}
    out.sort(key=lambda x: (-x["score"], order[x["key"]]))
    return out
