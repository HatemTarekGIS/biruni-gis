"""The systems of the engine's database, searchable by code, name, zone, country and city, and ranked by place.

The index is read once from ``proj.db`` (read only, deprecated entries left out) and kept."""
import math
import os
import re
import sqlite3
from dataclasses import dataclass

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProjUtils,
                       QgsRectangle, QgsSpatialIndex, QgsVectorLayer)

from .. import i18n
from ..regions.countries import _ROWS
from ..safe_files import sqlite_uri
from ..search_text import fold
from . import aliases, names

WORLD = os.path.join(os.path.dirname(os.path.dirname(__file__)), "resources", "data", "world.gpkg")
HORIZONTAL = ("projected", "geographic 2D")
EXPERT = ("vertical", "compound", "geographic 3D", "geocentric")
_TABLES = ("projected_crs", "geodetic_crs", "vertical_crs", "compound_crs")


@dataclass
class Entry:
    code: str                   # "EPSG:22992"
    name: str
    kind: str                   # projected, geographic 2D, geographic 3D, geocentric, vertical, compound
    area: str = ""              # the name of the area of use
    bounds: tuple = None        # (west, south, east, north); west > east across the antimeridian
    wgs84: bool = False         # on a WGS 84 datum
    number: str = ""
    hay: str = ""               # folded text for the search
    size: float = 1e9           # of the area, in square degrees

    def covers(self, lonlat):
        """Is the place inside the area of use? True when either is not known."""
        if lonlat is None or self.bounds is None:
            return True
        lon, lat = lonlat
        west, south, east, north = self.bounds
        inside = west <= lon <= east if west <= east else lon >= west or lon <= east
        return inside and south <= lat <= north

    def covers_all(self, places):
        return all(self.covers(p) for p in places or ())

    def rectangles(self):
        """The area as one rectangle, or two across the antimeridian."""
        if self.bounds is None:
            return []
        west, south, east, north = self.bounds
        if west <= east:
            return [(west, south, east, north)]
        return [(west, south, 180.0, north), (-180.0, south, east, north)]


_index = None
_by_code = {}
_language = None


def proj_db():
    for p in QgsProjUtils.searchPaths():
        db = os.path.join(p, "proj.db")
        if os.path.exists(db):
            return db
    return None


def _read(db):
    con = sqlite3.connect(sqlite_uri(db), uri=True)
    try:
        extents = {(a, str(c)): (name, south, north, west, east) for a, c, name, south, north, west, east in
                   con.execute("SELECT auth_name, code, name, south_lat, north_lat, west_lon, east_lon FROM extent")}
        usage = {}
        for table, auth, code, ea, ec in con.execute(
                "SELECT object_table_name, object_auth_name, object_code, extent_auth_name, extent_code FROM usage "
                "WHERE object_auth_name='EPSG' AND object_table_name IN (?,?,?,?)", _TABLES):
            usage.setdefault((table, str(code)), (ea, str(ec)))
        wgs = {str(c) for c, in con.execute(
            "SELECT g.code FROM geodetic_crs g JOIN geodetic_datum d ON d.auth_name=g.datum_auth_name AND "
            "d.code=g.datum_code WHERE g.auth_name='EPSG' AND d.name LIKE 'World Geodetic System 1984%'")}
        base = {str(c): str(g) for c, g in con.execute(
            "SELECT code, geodetic_crs_code FROM projected_crs WHERE auth_name='EPSG' AND geodetic_crs_auth_name='EPSG'")}
        rows = []
        for table in _TABLES:
            kind = {"projected_crs": "'projected'", "geodetic_crs": "type", "vertical_crs": "'vertical'",
                    "compound_crs": "'compound'"}[table]
            sql = f"SELECT code, name, {kind} FROM {table} WHERE auth_name='EPSG' AND deprecated=0"
            for code, name, type_ in con.execute(sql):
                code = str(code)
                if type_ == "other":
                    continue
                e = Entry(f"EPSG:{code}", name, type_, number=code)
                e.wgs84 = (base.get(code) if table == "projected_crs" else code) in wgs
                extent = extents.get(usage.get((table, code)))
                if extent:
                    e.area, south, north, west, east = extent
                    if None not in (south, north, west, east):
                        e.bounds = (west, south, east, north)
                        e.size = (north - south) * ((east - west) % 360 or 360)
                rows.append(e)
    finally:
        con.close()
    return rows


def _hay(e):
    words = [e.name, names.search_words(e.name, e.kind)]
    for part, arabic in aliases.WORDS.items():
        if part in e.name:
            words.append(arabic)
    return fold(" ".join(words))


def load():
    """[Entry], read once. [] when the database cannot be read."""
    global _index, _by_code, _language
    if _index is None:
        db = proj_db()
        try:
            _index = _read(db) if db else []
        except sqlite3.Error:
            _index = []
        _by_code = {e.code: e for e in _index}
        _language = None
    if _language != i18n.lang():
        for e in _index:
            e.hay = _hay(e)
        _language = i18n.lang()
    return _index


def reset():
    global _index, _language
    _index, _language = None, None
    names.reset()


def by_code(code):
    load()
    return _by_code.get(str(code or "").upper())


def entry_for(crs):
    """The entry of a system, or one made up for a system the database does not list (a custom one)."""
    if crs is None or not crs.isValid():
        return None
    found = by_code(crs.authid())
    if found is not None:
        return found
    kind = "geographic 2D" if crs.isGeographic() else "projected"
    box = crs.bounds()
    bounds = None
    if not box.isEmpty():
        bounds = (box.xMinimum(), box.yMinimum(), box.xMaximum(), box.yMaximum())
    name = crs.description() or crs.authid() or names.tr("Custom coordinate system")
    return Entry(crs.authid() or crs.toWkt(Qgis.CrsWktVariant.Preferred), name, kind, bounds=bounds)


def crs_of(code):
    """The system of an entry code (an authority code, or the definition of a custom one)."""
    if ":" in code and "[" not in code and not code.startswith("+"):
        return QgsCoordinateReferenceSystem(code)
    return parse_definition(code) or QgsCoordinateReferenceSystem()


def parse_definition(text):
    """A pasted WKT, PROJ string or ESRI code -> the system, or None when the text is none of these."""
    text = (text or "").strip()
    if not text:
        return None
    crs = None
    if re.match(r"(?is)^(PROJ|GEOG|GEOD|GEOCCS|COMPD|VERT|BOUND|ENGCRS|LOCAL)[A-Z_]*\s*\[", text):
        crs = QgsCoordinateReferenceSystem.fromWkt(text)
    elif text.startswith("+") and "+proj=" in text:
        crs = QgsCoordinateReferenceSystem.fromProj(text)
    else:
        m = re.match(r"(?i)^(esri|ignf|ogc)\s*:\s*([A-Za-z0-9._-]+)$", text)
        if m:
            crs = QgsCoordinateReferenceSystem(f"{m.group(1).upper()}:{m.group(2)}")
    return crs if crs is not None and crs.isValid() else None


# ---- places --------------------------------------------------------------------------------------------------------
_countries = None
_cities = None


def countries():
    """[(iso2, QgsGeometry)] of the bundled world map."""
    global _countries
    if _countries is None:
        geoms, index = {}, QgsSpatialIndex()
        layer = QgsVectorLayer(f"{WORLD}|layername=countries", "countries", "ogr") if os.path.exists(WORLD) else None
        if layer is not None and layer.isValid():
            for f in layer.getFeatures():
                g = f.geometry()
                if not g.isNull():
                    geoms[f.id()] = (str(f["iso_a2"] or "").upper(), QgsGeometry(g))
                    index.addFeature(f.id(), g.boundingBox())
        _countries = (geoms, index)
    return _countries


def country_at(lonlat):
    """ISO 3166 alpha-2 of the country holding a place, or ''."""
    if lonlat is None:
        return ""
    geoms, index = countries()
    lon, lat = lonlat
    point = QgsGeometry.fromPointXY(QgsPointXY(lon, lat))
    for fid in index.intersects(QgsRectangle(lon, lat, lon, lat)):
        iso, geom = geoms[fid]
        if geom.contains(point):
            return iso
    return ""


def cities():
    """{folded name: (lon, lat)}; of cities with the same name, the largest one."""
    global _cities
    if _cities is None:
        out = {}
        layer = QgsVectorLayer(f"{WORLD}|layername=cities", "cities", "ogr") if os.path.exists(WORLD) else None
        if layer is not None and layer.isValid():
            rows = sorted(layer.getFeatures(QgsFeatureRequest()), key=lambda f: f["pop_max"] or 0)
            for f in rows:
                g = f.geometry()
                if g.isNull():
                    continue
                p = g.asPoint()
                for key in (f["nameascii"], f["name"]):
                    if key:
                        out[fold(str(key))] = (p.x(), p.y())
        for name, place in aliases.CITIES.items():
            out[fold(name)] = place
            if name.startswith("ال"):
                out.setdefault(fold(name[2:]), place)
        _cities = out
    return _cities


def _country_of_query(q):
    """(iso2, English name) when the whole query names a country."""
    for row in _ROWS:
        cc, en, ar, native = row[0], row[1], row[2], row[3]
        if q in (fold(en), fold(ar), fold(native)):
            return cc, en
    cc = aliases.COUNTRY_WORDS.get(q) or next((v for k, v in aliases.COUNTRY_WORDS.items() if fold(k) == q), None)
    if cc:
        return cc, next((row[1] for row in _ROWS if row[0] == cc), "")
    return None


def national(cc):
    """The systems of a country that come first there."""
    if cc in aliases.NATIONAL:
        return aliases.NATIONAL[cc]
    for row in _ROWS:
        if row[0] == cc:
            return tuple(c for c in row[5] if not c.startswith(("EPSG:326", "EPSG:327")))
    return ()


# ---- ranking -------------------------------------------------------------------------------------------------------
def _is_utm_wgs84(e):
    return e.wgs84 and e.number.isdigit() and (32601 <= int(e.number) <= 32660 or 32701 <= int(e.number) <= 32760)


def tier(e, cc):
    """Smaller is earlier: the national frame of the country ``cc`` (of any country when not known), WGS 84 UTM,
    WGS 84 itself, Web Mercator, the other systems."""
    if cc:
        frame = national(cc)
        if e.code in frame:
            return (0, frame.index(e.code))
    else:
        if any(e.code in codes for codes in aliases.NATIONAL.values()):
            return (1, 1)
    if _is_utm_wgs84(e):
        return (1, 0)
    if e.code == "EPSG:4326":
        return (2, 0)
    if e.code == "EPSG:3857":
        return (3, 0)
    return (4, 0)


def rank(entries, place=None, favourites=(), cc=None):
    """Favourites, then the systems made for the place: national frame, WGS 84 UTM, then the older ones, the most
    local first."""
    if cc is None:
        cc = country_at(place)
    fav = set(favourites)

    def key(e):
        inside = e.covers(place)
        # outside its area a system is nobody's national frame "here": the national ones of any country lead
        return (e.code not in fav, not inside, e.kind not in HORIZONTAL, tier(e, cc if inside else ""),
                not _is_utm_like(e), _usual(e), e.size, e.name)

    return sorted(entries, key=key)


def _usual(e):
    """0 for a system named in a country's own short list."""
    return 0 if any(e.code in row[5] for row in _ROWS) else 1


def _is_utm_like(e):
    return "UTM zone" in e.name or " Belt" in e.name


def nearby(place, favourites=(), limit=8, expert=False):
    """Systems made for a place, best first. Without a place, the worldwide ones."""
    entries = load()
    kinds = HORIZONTAL + EXPERT if expert else HORIZONTAL
    if place is None:
        found = [e for code in ("EPSG:4326", "EPSG:3857") if (e := by_code(code))]
    else:
        # very wide systems (whole continents) say nothing about a place, apart from the two everyone knows
        found = [e for e in entries if e.kind in kinds and e.bounds is not None and e.covers(place)
                 and (e.size < 1500 or _is_utm_wgs84(e) or e.code in ("EPSG:4326", "EPSG:3857"))]
    return rank(found, place, favourites)[:limit]


_ZONE = re.compile(r"^(?:(utm|zone|المنطقه|منطقه|النطاق)\s*)*(\d{1,2})\s*(n|s|شمالا|شمال|جنوبا|جنوب|ش|ج)?$")


def search(query, place=None, favourites=(), limit=30, expert=False):
    """Systems matching what was typed, the right one first. ``place``: (lon, lat) of the data or of the map."""
    q = fold(query)
    if not q:
        return []
    entries = load()
    kinds = HORIZONTAL + EXPERT if expert else HORIZONTAL
    pool = [e for e in entries if e.kind in kinds]
    fav = set(favourites)
    code = re.match(r"^(?:epsg\s*)?(\d{3,6})$", q)
    zone = _ZONE.match(q)
    if code:                                                  # a code: that system, then codes that begin like it
        number = code.group(1)
        exact = by_code(f"EPSG:{number}")
        rest = rank([e for e in pool if e.number.startswith(number) and e is not exact], place, fav)
        return ([exact] if exact else []) + rest[:limit - bool(exact)]
    if zone and 1 <= int(zone.group(2)) <= 60 and (zone.group(1) or zone.group(3)):
        number, side = int(zone.group(2)), zone.group(3) or ""
        side = "N" if side in ("n", "ش") or side.startswith("شم") else "S" if side else ""
        pattern = re.compile(rf"UTM zone {number}{side or '[NS]'}$")
        found = [e for e in pool if pattern.search(e.name)]
        cc = country_at(place)
        fav_first = sorted(found, key=lambda e: (e.code not in fav, not e.covers(place), e.name.endswith("S"),
                                                 tier(e, cc), _usual(e), e.size, e.name))
        return fav_first[:limit]
    country = _country_of_query(q)
    if country:
        cc, english = country
        here = place if country_at(place) == cc else aliases.CAPITALS.get(cc)
        word = english.split()[0] if cc != "SA" else "Saudi"
        frame = national(cc)
        found = [e for e in pool if e.code in frame or word in e.area or e.name.startswith(english)]
        if here is not None:
            found += [e for e in pool if _is_utm_wgs84(e) and e.covers(here) and e not in found]
        return rank(found, here, fav, cc)[:limit]
    city = cities().get(q)
    words = q.split()
    matched = [e for e in pool if all(w in e.hay for w in words)]
    if city is not None:
        local = nearby(city, fav, limit, expert)
        return (local + [e for e in rank(matched, city, fav) if e not in local])[:limit]
    if not matched:                                           # the words may be in the area of use
        matched = [e for e in pool if all(w in f"{e.hay} {fold(e.area)}" for w in words)]
    # a name that begins with what was typed is a better match than one that only holds it
    cc = country_at(place)
    matched.sort(key=lambda e: (e.code not in fav, not _starts(e, q), not e.covers(place),
                                tier(e, cc if e.covers(place) else ""), not _is_utm_like(e), _usual(e), e.size, e.name))
    return matched[:limit]


def _starts(e, q):
    return fold(e.name).startswith(q)


def distance_km(a, b):
    p1, p2 = math.radians(a[1]), math.radians(b[1])
    h = (math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[0] - a[0]) / 2) ** 2)
    return 2 * 6371.0088 * math.asin(min(1.0, math.sqrt(h)))
