"""From the layers of the project to a .bmap file: what is published, and what never is.

A column is published only when it is chosen. Labels and legend texts are values too: when they come from a column
that was not chosen they are left out (the drawing itself stays).
"""
import datetime
import gzip
import hashlib
import json
import os
import re
import shutil
import tempfile

from qgis.core import QgsExpression, QgsFeatureRequest, QgsProject, QgsRectangle, QgsRenderContext, QgsVectorLayer

from ..i18n import tr
from ..mapservice import core as ms
from ..version import APP_NAME
from . import pack

ZOOMS = (16, 15, 14, 13, 12)       # the first that fits in the size limit
WARN_SIZE = 8_000_000
MAX_LAYERS = 40
MAX_FEATURES = 200_000
MAX_TEXT = 1000                    # characters of one value

# columns that usually hold personal data: not chosen until the user chooses them
_PERSONAL = re.compile(
    r"owner|person|applicant|tenant|citizen|customer|client|beneficiar|holder|surname|first_?name|last_?name|full_?name|"
    r"national|identity|passport|id_?(no|num|card)|iqama|phone|mobile|\btel\b|whats|e-?mail|iban|bank|birth|salary|"
    r"مالك|ملاك|مواطن|شاغل|مستأجر|مستاجر|مستفيد|صاحب|عميل|مقدم|هوية|الهويه|قومي|بطاقة|جواز|إقامة|اقامة|جوال|هاتف|"
    r"موبايل|محمول|تليفون|واتس|بريد|إيميل|ايميل|آيبان|ايبان|حساب|ميلاد|راتب|اسم ال(شخص|مالك|مواطن)", re.IGNORECASE)
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_LONG_NUMBER = re.compile(r"^\+?\d{9,15}$")
_SAMPLE = 200
# expression functions that can read a column, or another layer, without naming the column
_INDIRECT = {"eval", "eval_template", "attribute", "attributes", "represent_attributes", "represent_value",
             "display_expression", "maptip", "get_feature", "get_feature_by_id", "$currentfeature", "aggregate",
             "relation_aggregate", "overlay_intersects", "overlay_contains", "overlay_crosses", "overlay_equals",
             "overlay_touches", "overlay_disjoint", "overlay_within", "overlay_nearest", "raster_value", "from_json",
             "json_to_map", "decode_uri", "layer_property", "lookup", "@feature"}


class BuildError(Exception):
    pass


def fields_of(layer):
    """The columns that can be published. -> [dict(index, name, title, personal)]"""
    from ..share.webmap import popup_fields

    out = [{"index": i, "name": layer.fields()[i].name(), "title": t, "personal": False}
           for i, t in popup_fields(layer)]
    seen, hits = [0] * len(out), [0] * len(out)
    for n, f in enumerate(layer.getFeatures()):
        if n >= _SAMPLE:
            break
        for k, d in enumerate(out):
            v = f.attribute(d["index"])
            if not isinstance(v, (str, int)) or isinstance(v, bool) or str(v).strip() == "":
                continue
            seen[k] += 1
            s = re.sub(r"[\s()-]", "", str(v))
            hits[k] += bool(_EMAIL.match(s) or _LONG_NUMBER.match(s))
    for k, d in enumerate(out):
        d["personal"] = bool(_PERSONAL.search(d["name"]) or _PERSONAL.search(d["title"])
                             or (seen[k] and hits[k] * 2 >= seen[k]))
    return out


def default_fields(layer):
    return [d["name"] for d in fields_of(layer) if not d["personal"]]


def _columns(expression, layer):
    """The columns an expression reads, or None when that cannot be told (then nothing of it is published)."""
    e = QgsExpression(expression)
    if e.hasParserError():
        return None
    cols = set(e.referencedColumns())
    if QgsFeatureRequest.ALL_ATTRIBUTES in cols or _INDIRECT & set(e.referencedFunctions()) or \
            {"feature", "current_feature", "current_parent_feature"} & set(e.referencedVariables()):
        return None
    names = {f.name().lower(): f.name() for f in layer.fields()}
    return {names.get(c.lower(), c) for c in cols}


def _labels_allowed(layer, chosen):
    from ..share.styles import label_expression

    text = label_expression(layer)
    if not text:
        return True
    cols = _columns(text, layer)
    return cols is not None and cols <= chosen


def _legend_allowed(layer, chosen):
    r = layer.renderer()
    if r is None:
        return True
    cols = set()
    for a in r.usedAttributes(QgsRenderContext()):
        c = {a} if layer.fields().lookupField(a) >= 0 else _columns(a, layer)
        if c is None:
            return False
        cols |= c
    return cols <= chosen


def _walk(c, b):
    if isinstance(c[0], (int, float)):
        b[0], b[1], b[2], b[3] = min(b[0], c[0]), min(b[1], c[1]), max(b[2], c[0]), max(b[3], c[1])
    else:
        for x in c:
            _walk(x, b)


def _bbox(g):
    b = [181.0, 91.0, -181.0, -91.0]
    for part in (g["geometries"] if g["type"] == "GeometryCollection" else [g]):
        if part["coordinates"]:
            _walk(part["coordinates"], b)
    return [round(x, 6) for x in b]


def _mark(g):
    """A short fingerprint of a shape: the reader's page finds what changed between two versions with it."""
    return hashlib.sha256(json.dumps(g, separators=(",", ":")).encode()).hexdigest()[:8]


def _short(v):
    return v[:MAX_TEXT] if isinstance(v, str) else v


def collect(layers, fields, project, say):
    """-> (entries for the viewer, {layer id: the features of the tiles}, the attribute table, bounds, warnings)"""
    from ..share.pages_publish import _labels, _paint

    entries, tiles, table, warnings = [], {}, {}, []
    bounds = QgsRectangle()
    bounds.setNull()
    total = 0
    for i, lyr in enumerate(layers):
        say(5 + 45 * i // max(1, len(layers)), lyr.name())
        total += max(0, lyr.featureCount())
        if total > MAX_FEATURES:
            raise BuildError(tr("There are too many features for one map (the limit is {n}). Choose fewer layers, or "
                                "filter them first.").format(n=f"{MAX_FEATURES:,}"))
        chosen = set(fields.get(lyr.id(), ()))
        avail = fields_of(lyr)
        # _collect() matches the display name or the real name: two columns may share a display name
        hide = [d["name"] for d in avail if d["name"] not in chosen]
        d = ms._collect(lyr, project, {lyr.id(): hide}, max_labels=MAX_FEATURES)
        if not d["full"]:
            warnings.append(tr("{name}: nothing to publish (no features drawn).").format(name=lyr.name()))
            continue
        lid = f"l{i}"
        if not _labels_allowed(lyr, chosen):
            for f in d["tiles"]:
                f["properties"].pop("_l", None)
            warnings.append(tr("{name}: the labels show a column that is not published, so they were left out.")
                            .format(name=lyr.name()))
        legend = [{"label": x.get("label") or "", "color": (x.get("style") or {}).get("fillColor")
                   or (x.get("style") or {}).get("color") or "#3388ff"} for x in d["legend"] or []]
        if len(legend) > 1 and not _legend_allowed(lyr, chosen):
            legend = []
            warnings.append(tr("{name}: the colours follow a column that is not published, so the legend was left "
                               "out.").format(name=lyr.name()))
        bounds.combineExtentWith(d["bounds"])
        # hidden columns that share a chosen column's display name are gone; keep the order of the form
        table[lid] = {"fields": d["fields"], "rows": [
            [f["id"], _bbox(f["geometry"])] + [_short(f["properties"].get(n)) for n in d["fields"]] for f in d["full"]],
            "g": [_mark(f["geometry"]) for f in d["full"]]}
        tiles[lid] = d["tiles"]
        entries.append({"id": lid, "name": lyr.name(), "kind": d["kind"], "count": len(d["full"]),
                        "legend": legend[:60], "paint": _paint(d["kind"], d["styles"], lid) + [_labels(d["kind"], lid)]})
    return entries, tiles, table, bounds, warnings


def _tiles(tiles, title, zoom, tmp):
    gpkg, out = os.path.join(tmp, "t.gpkg"), os.path.join(tmp, f"z{zoom}.pmtiles")
    if not os.path.exists(gpkg):
        for lid, feats in tiles.items():
            p = os.path.join(tmp, lid + ".geojson")
            ms._dump(p, {"type": "FeatureCollection", "features": feats})
            ms._translate(gpkg, p, lid, format="GPKG", layerName=lid,
                          accessMode="update" if os.path.exists(gpkg) else None)
    # the driver's own limits drop features silently in crowded tiles: raised, so nothing goes missing
    ms._translate(out, gpkg, "PMTiles", format="PMTiles", datasetCreationOptions=[
        "MINZOOM=0", f"MAXZOOM={zoom}", "NAME=map", "MAX_SIZE=8000000", f"MAX_FEATURES={MAX_FEATURES}"])
    with open(out, "rb") as f:
        return f.read()


def build(layers, fields, title, key, map_id, rev, by="", project=None, seed=None, progress=None):
    """Make the file of a map.

    fields: {layer id: [column names to publish]}; a layer that is not there publishes no columns.
    -> dict(data: bytes, size, pub, zoom, layers: [(name, count)], warnings)"""
    project = project or QgsProject.instance()
    say = progress or (lambda pct, text="": None)
    layers = [x for x in layers if isinstance(x, QgsVectorLayer) and x.isValid() and x.isSpatial()]
    if not layers:
        raise BuildError(tr("Choose at least one layer."))
    if len(layers) > MAX_LAYERS:
        raise BuildError(tr("Choose at most {n} layers.").format(n=MAX_LAYERS))
    seed = seed or ms._seed()
    title = (title or project.title() or APP_NAME).strip()[:120]
    entries, tiles, table, bounds, warnings = collect(layers, fields, project, say)
    if not entries:
        raise BuildError(tr("Nothing to publish."))
    attrs = gzip.compress(json.dumps(table, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9, mtime=0)
    info = {"v": 1, "title": title, "by": (by or "").strip()[:80], "layers": entries,
            "made": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "bounds": [round(v, 6) for v in (bounds.xMinimum(), bounds.yMinimum(), bounds.xMaximum(),
                                             bounds.yMaximum())]}
    tmp = tempfile.mkdtemp(prefix="biruni_pubmap_")
    try:
        blob = None
        for zoom in ZOOMS:
            say(60, tr("Vector tiles"))
            pm = _tiles(tiles, title, zoom, tmp)
            if len(pm) + len(attrs) > pack.MAX_FILE - 1_000_000:
                continue
            say(90, tr("Encrypting…"))
            blob = pack.pack({"map.pmtiles": pm, "attrs.json.gz": attrs}, dict(info, zoom=zoom), key, seed, map_id, rev)
            if len(blob) <= pack.MAX_FILE:
                break
            blob = None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if blob is None:
        raise BuildError(tr("The map is larger than {n} MB. Choose fewer layers or columns.").format(
            n=pack.MAX_FILE // 1_000_000))
    if len(blob) > WARN_SIZE:
        warnings.append(tr("The map is {n} MB: it will open slowly on phones with a weak connection.").format(
            n=round(len(blob) / 1e6, 1)))
    say(100, "")
    from ..secure import crypto

    return {"data": blob, "size": len(blob), "pub": crypto.public_key(seed).hex(), "zoom": zoom,
            "layers": [(e["name"], e["count"]) for e in entries], "warnings": warnings}
