"""The operations between two coordinate systems: which exist here, how accurate they are said to be, which one is used.

Every point is in x, y order (easting or longitude first), and every place given as ``lonlat`` is WGS 84 degrees."""
import datetime
import getpass
import hashlib
import math
import re
import sqlite3
from dataclasses import dataclass, field

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsCoordinateTransformContext, QgsDatumTransform, QgsDistanceArea, QgsPoint, QgsPointXY,
                       QgsRasterLayer, QgsRectangle, QgsVectorLayer)

from ..i18n import tr
from ..proj_grids import covers
from ..safe_files import sqlite_uri

AIN_EL_ABD, WGS84_DATUM = "ainelabd", "wgs84"
# Routes from Ain el Abd to WGS 84 through a Saudi frame: (the frame, step from Ain el Abd, step to WGS 84)
CHAINS = (("EPSG:9333", "9362", "9383"),     # KSA-GRF17
          ("EPSG:8818", "8824", "8822"))     # MTRF-2000
TOLERANCE_M = 0.001
_TABLES = ("helmert_transformation", "grid_transformation", "other_transformation", "concatenated_operation")
_STEPS = {}


@dataclass
class Operation:
    key: str                                    # stays the same between starts: the EPSG codes, or a hash of ``proj``
    name: str
    proj: str                                   # what the engine's transform context stores
    accuracy: float = None                      # metres, as stated; None: not known
    steps: list = field(default_factory=list)   # [(authority code, name, accuracy or None)]
    area: str = ""                              # its area of use, in words
    bounds: object = None                       # QgsRectangle in longitude and latitude, or None
    grids: list = field(default_factory=list)   # [{"name", "url", "size", "open", "here"}]
    available: bool = True                      # every grid is on this computer
    chain: bool = False                         # composed by Biruni of two operations
    inside: bool = None                         # whether the points asked about are inside its area


@dataclass
class InUse:
    operation: Operation = None                 # None: none is needed
    source: str = "engine"                      # "engine", "project" (stored in it) or "rule" (a rule of Biruni in it)
    fallback: bool = False                      # an approximate operation is used because a grid is missing


# ---- systems ---------------------------------------------------------------------------------
def wgs84():
    return QgsCoordinateReferenceSystem("EPSG:4326")


def crs_id(crs):
    """A name for a system that stays the same after the project is saved and opened again."""
    return crs.authid() or "proj:" + crs.toProj()


def datum_id(crs):
    """A short name of the datum under a system ("" when it cannot be told)."""
    if not crs.isValid():
        return ""
    m = re.search(r'(?:DATUM|ENSEMBLE|TRF)\["([^"]+)"', crs.toWkt(Qgis.CrsWktVariant.Wkt2_2019))
    name = re.sub(r"[^a-z0-9]", "", m.group(1).lower().replace("ensemble", "")) if m else ""
    if "ainelabd" in name:
        return AIN_EL_ABD
    if "worldgeodeticsystem1984" in name or name in ("wgs84", "wgs1984", "dwgs1984"):
        return WGS84_DATUM
    return name or crs.toProj()


# ---- running one operation ---------------------------------------------------------------------
def _run(proj, src, dst, x, y, z=0.0, reverse=False):
    xf = QgsCoordinateTransform(src, dst, QgsCoordinateTransformContext())
    if proj:
        xf.setCoordinateOperation(proj)
    xf.setAllowFallbackTransforms(False)
    p = QgsPoint(x, y, z)
    p.transform(xf, Qgis.TransformDirection.Reverse if reverse else Qgis.TransformDirection.Forward, True)
    if not (math.isfinite(p.x()) and math.isfinite(p.y())):
        raise ValueError("the operation cannot place this point")
    return p.x(), p.y(), p.z()


def transform(op, src, dst, x, y, z=0.0):
    """One point by this operation and no other; x is the easting or longitude. -> (x, y, z)"""
    return _run(op.proj if op is not None else "", src, dst, x, y, z)


def from_lonlat(crs, lon, lat):
    """A WGS 84 place in a system's numbers (only to have a point to try operations on)."""
    p = QgsCoordinateTransform(wgs84(), crs, QgsCoordinateTransformContext()).transform(QgsPointXY(lon, lat))
    return p.x(), p.y()


def to_lonlat(crs, x, y, context=None):
    p = QgsCoordinateTransform(crs, wgs84(), context or QgsCoordinateTransformContext()).transform(QgsPointXY(x, y))
    return p.x(), p.y()


def offset(a, b):
    """From WGS 84 place ``a`` to place ``b``. -> (metres east, metres north)"""
    d = QgsDistanceArea()
    d.setSourceCrs(wgs84(), QgsCoordinateTransformContext())
    d.setEllipsoid("EPSG:7030")
    p, q = QgsPointXY(*a), QgsPointXY(*b)
    length = d.measureLine(p, q)
    if length < 1e-7:
        return 0.0, 0.0
    bearing = d.bearing(p, q)
    return length * math.sin(bearing), length * math.cos(bearing)


def shift(a, b, src, dst, lonlat):
    """How far ``b`` puts the place from where ``a`` puts it. -> (metres east, metres north)"""
    x, y = from_lonlat(src, *lonlat)
    pa, pb = transform(a, src, dst, x, y), transform(b, src, dst, x, y)
    return offset(to_lonlat(dst, *pa[:2]), to_lonlat(dst, *pb[:2]))


def direction_text(east, north):
    names = (tr("north"), tr("north-east"), tr("east"), tr("south-east"), tr("south"), tr("south-west"), tr("west"),
             tr("north-west"))
    return names[int(round(math.degrees(math.atan2(east, north)) / 45.0)) % 8]


def accuracy_text(op):
    """«±18 m», «about 3 m (2 m + 1 m, as stated by EPSG)» or «accuracy unknown»."""
    if op.accuracy is None:
        return tr("accuracy unknown")
    if op.chain:
        parts = " + ".join(f"{a:g} m" for _c, _n, a in op.steps if a is not None)
        return tr("about {a} m ({p}, as stated by EPSG)").format(a=f"{op.accuracy:g}", p=parts)
    return f"±{op.accuracy:g} m"


# ---- which operations exist ---------------------------------------------------------------------
def _step(code):
    """(name, accuracy) of an EPSG transformation, None when the code is not one (a map projection, say)."""
    if code not in _STEPS:
        from ..regional_crs import proj_db

        found = None
        try:
            con = sqlite3.connect(sqlite_uri(proj_db()), uri=True)
            try:
                for table in _TABLES:
                    row = con.execute(f"SELECT name, accuracy FROM {table} WHERE auth_name='EPSG' AND code=?",
                                      (code,)).fetchone()
                    if row:
                        found = (row[0], float(row[1]) if row[1] not in (None, "") else None)
                        break
            finally:
                con.close()
        except (sqlite3.Error, ValueError, OSError):
            return None
        _STEPS[code] = found
    return _STEPS[code]


def _proj_key(proj):
    return "proj:" + hashlib.sha1(proj.encode("utf-8")).hexdigest()[:16]


def codes_of(key):
    """The set of EPSG transformation codes of a key (empty for one known only by its string)."""
    return frozenset(key[5:].split("+")) if key.startswith("EPSG:") else frozenset()


def _operation(details):
    steps = []
    for single in details.operationDetails:
        code = str(single.code or "")
        found = _step(code) if code and "EPSG" in (single.authority or "") else None
        if found:
            steps.append((f"EPSG:{code}", found[0], found[1]))
    key = "EPSG:" + "+".join(s[0].split(":")[1] for s in steps) if steps else _proj_key(details.proj or "")
    accuracy = details.accuracy if details.accuracy is not None and details.accuracy >= 0 else None
    grids = [{"name": g.shortName, "url": g.url, "size": None, "open": g.openLicense, "here": g.isAvailable}
             for g in details.grids]
    bounds = details.bounds if details.bounds is not None and not details.bounds.isNull() else None
    return Operation(key, " + ".join(s[1] for s in steps) or details.name or "", details.proj or "", accuracy, steps,
                     details.areaOfUse or "", bounds, grids, details.isAvailable)


def _published(src, dst):
    try:
        return [_operation(d) for d in QgsDatumTransform.operations(src, dst) if d.proj]
    except Exception:  # noqa: BLE001 - a pair PROJ cannot work with has no operations
        return []


def _pipeline_steps(proj):
    text = proj.strip()
    if text.startswith("+proj=pipeline"):
        head, *steps = re.split(r"\s*\+step\s+", text)
        return [s.strip() for s in steps] if head.strip() == "+proj=pipeline" else None
    return [text] if text.startswith("+proj=") else None


def compose(first, second):
    """One pipeline that does ``first`` and then ``second``, or "" when they cannot be joined."""
    a, b = _pipeline_steps(first), _pipeline_steps(second)
    if a is None or b is None:
        return ""
    # leaving radians for degrees and coming straight back says nothing
    to_degrees = "+proj=unitconvert +xy_in=rad +xy_out=deg"
    to_radians = "+proj=unitconvert +xy_in=deg +xy_out=rad"
    while a and b and a[-1] == to_degrees and b[0] == to_radians:
        a, b = a[:-1], b[1:]
    return "+proj=pipeline " + " ".join("+step " + s for s in a + b)


def _metres_apart(crs, a, b):
    scale = 111320.0 if crs.isGeographic() else 1.0
    return math.hypot(a[0] - b[0], a[1] - b[1]) * scale


def checked(proj, first, second, src, mid, dst, places):
    """Whether the composed string equals the two steps to 1 mm, both ways, and leaves heights alone."""
    try:
        for lon, lat in places:
            x, y = from_lonlat(src, lon, lat)
            one = _run(first, src, mid, x, y, 100.0)
            two = _run(second, mid, dst, *one)
            got = _run(proj, src, dst, x, y, 100.0)
            if _metres_apart(dst, got, two) > TOLERANCE_M or abs(got[2] - 100.0) > TOLERANCE_M \
                    or abs(two[2] - 100.0) > TOLERANCE_M:
                return False
            back = _run(second, mid, dst, *got, reverse=True)
            back = _run(first, src, mid, *back, reverse=True)
            mine = _run(proj, src, dst, *got, reverse=True)
            if _metres_apart(src, mine, back) > TOLERANCE_M or abs(mine[2] - 100.0) > TOLERANCE_M:
                return False
    except Exception:  # noqa: BLE001 - a chain that cannot be proved is not offered
        return False
    return bool(places)


def _with_code(ops, code):
    return next((o for o in ops if o.key == f"EPSG:{code}"), None)


def _chains(src, dst, places):
    pair = (datum_id(src), datum_id(dst))
    if pair not in ((AIN_EL_ABD, WGS84_DATUM), (WGS84_DATUM, AIN_EL_ABD)) \
            or src.hasVerticalAxis() or dst.hasVerticalAxis():     # heights are not composed
        return []
    out = []
    for frame, from_ain, to_wgs in CHAINS:
        mid = QgsCoordinateReferenceSystem(frame)
        codes = (from_ain, to_wgs) if pair[0] == AIN_EL_ABD else (to_wgs, from_ain)
        a = _with_code(_published(src, mid), codes[0])
        b = _with_code(_published(mid, dst), codes[1])
        if a is None or b is None or not (a.available and b.available):
            continue
        proj = compose(a.proj, b.proj)
        bounds = None
        if a.bounds is not None and b.bounds is not None:
            bounds = QgsRectangle(a.bounds).intersect(b.bounds)
        where = list(places[:4])
        if bounds is not None and not any(covers(bounds, p) for p in where):
            where.append((bounds.center().x(), bounds.center().y()))
        if not proj or not checked(proj, a.proj, b.proj, src, mid, dst, where):
            continue
        steps = a.steps + b.steps
        accuracy = sum(s[2] for s in steps) if all(s[2] is not None for s in steps) else None
        area = (a if pair[0] == AIN_EL_ABD else b).area
        out.append(Operation("EPSG:" + "+".join(codes), " + ".join(s[1] for s in steps), proj, accuracy, steps, area,
                             bounds, [], True, True))
    return out


def _order(op):
    group = 2 if op.inside is False else 0 if op.available else 1
    return group, op.accuracy if op.accuracy is not None else 1e9, op.chain, op.name


def candidates(src, dst, lonlat=(), context=None):
    """Every operation, composed chains included: usable ones first, by stated accuracy. ``lonlat``: [(lon, lat)] of the
    data. -> [Operation]"""
    if not (src.isValid() and dst.isValid()):
        return []
    places = [tuple(p) for p in lonlat or ()]
    out = _published(src, dst)
    out += _chains(src, dst, places)
    for op in out:
        op.inside = all(covers(op.bounds, p) for p in places) if places else None
    out.sort(key=_order)
    return out


def same_place(a, b, src, dst, places):
    """Whether two operation strings put the places at the same spot (1 mm)."""
    try:
        return bool(places) and all(
            _metres_apart(dst, _run(a, src, dst, *from_lonlat(src, *p)), _run(b, src, dst, *from_lonlat(src, *p)))
            <= TOLERANCE_M for p in places)
    except Exception:  # noqa: BLE001
        return False


def _places_for(crs, lonlat):
    if lonlat:
        return [tuple(p) for p in lonlat]
    b = crs.bounds()
    return [] if b is None or b.isEmpty() else [(b.center().x(), b.center().y())]


def engine_use(src, dst, context, place):
    """What the engine does with one place under this context. -> (operation string, fallback)"""
    xf = QgsCoordinateTransform(src, dst, context)
    xf.transform(QgsPointXY(*from_lonlat(src, *place)))
    return xf.instantiatedCoordinateOperationDetails().proj or xf.coordinateOperation() or "", \
        bool(xf.fallbackOperationOccurred())


def in_use(src, dst, project, lonlat=()):
    """-> InUse"""
    if not (src.isValid() and dst.isValid()) or datum_id(src) == datum_id(dst):
        return InUse()
    context = project.transformContext()
    places = _places_for(src, lonlat)
    stored = context.calculateCoordinateOperation(src, dst)
    source, fallback = "engine", False
    if stored:
        from . import record

        source = "rule" if record.rule_for(project, src, dst) else "project"
    used = ""
    if places:
        try:
            used, fallback = engine_use(src, dst, context, places[0])
        except Exception:  # noqa: BLE001 - a point the operation cannot place
            fallback = bool(stored)
    every = candidates(src, dst, lonlat)
    wanted = stored
    if stored and context.mustReverseCoordinateOperation(src, dst):
        # written for the other direction: find it there, and take the same one in this direction
        other = next((o for o in candidates(dst, src, lonlat) if o.proj == stored), None)
        match = next((o for o in every if other is not None and codes_of(o.key)
                      and codes_of(o.key) == codes_of(other.key)), None)
        wanted = match.proj if match is not None else stored
    found = next((o for o in every if o.proj == (wanted or used)), None)
    if found is not None and stored and not found.available:
        fallback = True
    if found is None or fallback:
        running = next((o for o in every if o.proj == used), None) or \
            next((o for o in every if o.available and used and same_place(o.proj, used, src, dst, places[:1])), None)
        if found is None:
            found = running
        if found is None and (wanted or used):
            found = Operation(_proj_key(wanted or used), tr("An operation not listed by the engine"), wanted or used)
    return InUse(found, source, fallback)


# ---- choosing ----------------------------------------------------------------------------------
def _layers(project):
    return [lyr for lyr in project.mapLayers().values()
            if isinstance(lyr, (QgsVectorLayer, QgsRasterLayer)) and lyr.crs().isValid()
            and not (isinstance(lyr, QgsVectorLayer) and not lyr.isSpatial())]


def layer_place(layer):
    """(lon, lat) of the middle of a layer's data, or None."""
    try:
        extent = layer.extent()
        if extent.isNull() or not math.isfinite(extent.xMinimum()):
            return None
        lon, lat = to_lonlat(layer.crs(), extent.center().x(), extent.center().y())
    except Exception:  # noqa: BLE001 - numbers its system cannot hold
        return None
    return (lon, lat) if -180 <= lon <= 180 and -90 <= lat <= 90 else None


def places_of(project, datum):
    """The middle of every layer on a datum."""
    return [p for p in (layer_place(lyr) for lyr in _layers(project) if datum_id(lyr.crs()) == datum) if p]


def _systems(project, extra=()):
    out = {}
    for crs in [*extra, project.crs(), *(lyr.crs() for lyr in _layers(project)), wgs84(),
                QgsCoordinateReferenceSystem("EPSG:3857")]:
        if crs.isValid():
            out.setdefault(crs_id(crs), crs)
    return out


def pairs_between(project, first, second, extra=()):
    """Every (system on datum ``first``, system on datum ``second``) the project can ask for."""
    systems = list(_systems(project, extra).values())
    return [(a, b) for a in systems if datum_id(a) == first for b in systems if datum_id(b) == second]


def affected(project, op, src, dst):
    """The pairs ``pin`` would write and the layers that would move. -> (pairs, layers)"""
    first, second = datum_id(src), datum_id(dst)
    if first == second:
        return [], []
    pairs = pairs_between(project, first, second, (src, dst))
    on_map = datum_id(project.crs())
    moving = {first: second, second: first}
    layers = [lyr for lyr in _layers(project) if moving.get(datum_id(lyr.crs())) == on_map]
    return pairs, layers


def stored_state(context, a, b):
    """What a context holds for a pair. -> (operation string, written the other way round, fallback allowed)"""
    text = context.calculateCoordinateOperation(a, b)
    if not text:
        return "", False, True
    return text, bool(context.mustReverseCoordinateOperation(a, b)), bool(context.allowFallbackTransform(a, b))


def put_state(context, a, b, state):
    text, reverse, fallback = state
    context.removeCoordinateOperation(a, b)
    context.removeCoordinateOperation(b, a)
    if text:
        context.addCoordinateOperation(*((b, a) if reverse else (a, b)), text, fallback)


def for_pair(op, a, b, places):
    """``op``'s counterpart between two other systems of the same datums, or None."""
    wanted = codes_of(op.key)
    if not wanted:
        return None
    return next((o for o in candidates(a, b, places) if codes_of(o.key) == wanted and o.available), None)


def who():
    name = QgsApplication.userFullName() or ""
    if not name:
        try:
            name = getpass.getuser()
        except Exception:  # noqa: BLE001 - no user name on this account
            name = ""
    return name


def pin(project, op, src, dst):
    """Use ``op`` for every pair of this datum in the project, keep the rule and a line of history. -> a token for undo"""
    from . import record

    if not op.available:
        raise ValueError(tr("A grid file this operation needs is not on this computer."))
    first, second = datum_id(src), datum_id(dst)
    if first == second:
        raise ValueError(tr("These two systems share a datum: there is nothing to choose."))
    places = places_of(project, first) or places_of(project, second)
    before_use = in_use(src, dst, project, places[:1]).operation
    pairs, layers = affected(project, op, src, dst)
    context = QgsCoordinateTransformContext(project.transformContext())
    previous = []
    given = (crs_id(src), crs_id(dst))
    for a, b in pairs:
        chosen = op if (crs_id(a), crs_id(b)) == given else for_pair(op, a, b, places[:1])
        if chosen is None:
            continue
        previous.append((a, b, stored_state(project.transformContext(), a, b)))
        put_state(context, a, b, (chosen.proj, False, True))
    if not previous:
        raise ValueError(tr("This operation could not be written for any pair of the project."))
    metres = 0.0
    place = (places or _places_for(src, ()))[:1]
    if place and before_use is not None:
        try:
            metres = math.hypot(*shift(before_use, op, src, dst, place[0]))
        except Exception:  # noqa: BLE001 - the history line is kept without the distance
            metres = None
    rules = record.rules(project)
    token = {"pairs": previous, "rules": rules, "key": op.key, "datums": (first, second), "metres": metres, "layers": len(layers),
             "from": before_use.name if before_use is not None else "", "to": op.name}
    project.setTransformContext(context)
    rule = {"a": first, "b": second, "key": op.key, "name": op.name, "from": token["from"],
            "before": [[crs_id(a), crs_id(b), *state] for a, b, state in previous]}
    record.set_rules(project, [r for r in rules if {r["a"], r["b"]} != {first, second}] + [rule])
    record.add_history(project, what="pin", before=token["from"], after=op.name, metres=metres)
    for lyr in layers:
        lyr.triggerRepaint()
    return token


def undo(project, token):
    from . import record

    context = QgsCoordinateTransformContext(project.transformContext())
    first, second = token["datums"]
    done = set()
    for a, b, state in token["pairs"]:
        put_state(context, a, b, state)
        done.add((crs_id(a), crs_id(b)))
    # pairs the rule wrote afterwards, for layers added since
    rule = next((r for r in record.rules(project) if (r["a"], r["b"]) == (first, second)), None)
    systems = _systems(project)
    for a_id, b_id, text, reverse, fallback in (rule or {}).get("before", []):
        if (a_id, b_id) not in done and a_id in systems and b_id in systems:
            put_state(context, systems[a_id], systems[b_id], (text, reverse, fallback))
    project.setTransformContext(context)
    record.set_rules(project, token["rules"])
    record.add_history(project, what="undo", before=token["to"], after=token["from"], metres=token["metres"])
    for lyr in _layers(project):
        lyr.triggerRepaint()


def saved_token(project, src, dst):
    """The token of the rule in force between two datums, rebuilt from the project (for undo after reopening)."""
    from . import record

    rule = record.rule_for(project, src, dst)
    if rule is None:
        return None
    systems = _systems(project, (src, dst))
    pairs = [(systems[a], systems[b], (text, reverse, fallback))
             for a, b, text, reverse, fallback in rule.get("before", []) if a in systems and b in systems]
    others = [r for r in record.rules(project) if (r["a"], r["b"]) != (rule["a"], rule["b"])]
    return {"pairs": pairs, "rules": others, "datums": (rule["a"], rule["b"]), "metres": None, "layers": 0,
            "from": rule.get("from", ""), "to": rule.get("name", "")}


def apply_rules(project):
    """The project's rules for systems that arrived after the choice: only pairs with nothing stored are written.
    -> the number written"""
    from . import record

    rules = record.rules(project)
    if not rules:
        return 0
    context = QgsCoordinateTransformContext(project.transformContext())
    written = 0
    for rule in rules:
        codes = codes_of(rule.get("key", ""))
        if not codes:
            continue
        places = places_of(project, rule["a"]) or places_of(project, rule["b"])
        for a, b in pairs_between(project, rule["a"], rule["b"]):
            if context.calculateCoordinateOperation(a, b):
                continue
            found = for_pair(Operation(rule["key"], "", ""), a, b, places[:1])
            if found is None:
                continue
            put_state(context, a, b, (found.proj, False, True))
            rule.setdefault("before", []).append([crs_id(a), crs_id(b), "", False, True])
            written += 1
    if written:
        project.setTransformContext(context)
        record.set_rules(project, rules)
    return written


def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
