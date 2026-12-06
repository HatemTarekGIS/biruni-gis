r"""Build the world map of the visitors section on the site from the bundled world dataset:

  docs\site\assets\world.svg        light land shapes in the Equal Earth projection (viewBox 0 0 1000 H)
  docs\site\assets\countries.json   {ISO-2: [x, y, "English name", "الاسم العربي"]}, projected label points

The same projection is in docs\site\assets\visitors-map.js (tests\test_stats_worker.py checks that both agree).
Natural Earth marks France, Norway, Kosovo, Taiwan and a few more with a bad ISO code; FIXUPS below put them right.

usage: engine\bin\python-qgis.bat scripts\make_site_map.py
"""
import json
import math
import os

from osgeo import gdal, ogr

gdal.UseExceptions()
ogr.UseExceptions()

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, "app", "plugins", "biruni", "resources", "data", "world.gpkg")
OUT_DIR = os.path.join(ROOT, "docs", "site", "assets")

# ---- projection (keep in step with visitors-map.js) --------------------------------------------------------------
A1, A2, A3, A4 = 1.340264, -0.081106, 0.000893, 0.003796
WIDTH = 1000.0
LAT_TOP, LAT_BOTTOM = 84.0, -58.0     # Antarctica is left out, the poles are cut


def equal_earth(lon, lat):
    """Equal Earth (Savric, Patterson, Jenny 2018), unit sphere -> (x, y), y up."""
    lam = math.radians(lon)
    th = math.asin(math.sqrt(3) / 2 * math.sin(math.radians(lat)))
    t2 = th * th
    t6 = t2 ** 3
    x = 2 * math.sqrt(3) * lam * math.cos(th) / (3 * (A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2)))
    y = th * (A1 + A2 * t2 + t6 * (A3 + A4 * t2))
    return x, y


_X0 = equal_earth(-180, 0)[0]
_X1 = equal_earth(180, 0)[0]
_YT = equal_earth(0, LAT_TOP)[1]
_YB = equal_earth(0, LAT_BOTTOM)[1]
SCALE = WIDTH / (_X1 - _X0)
HEIGHT = (_YT - _YB) * SCALE


def project(lon, lat):
    """(lon, lat) -> (px, py) in the 1000 x HEIGHT frame of world.svg (y down)."""
    x, y = equal_earth(lon, lat)
    return (x - _X0) * SCALE, (_YT - y) * SCALE


# ---- country fix-ups ---------------------------------------------------------------------------------------------
# adm0_a3 -> ISO-2 for the features Natural Earth leaves as -99 (or 'CN-TW'); '' = drawn, never counted
FIXUPS = {
    "FRA": "FR", "NOR": "NO", "KOS": "XK", "TWN": "TW", "SOL": "SO", "CYN": "CY",
    "IOA": "CX", "ATC": "AU", "KAS": "",
}
# countries and territories the 50 m dataset has no shape for: ISO-2 -> (lon, lat, English, Arabic)
EXTRA = {
    "GI": (-5.35, 36.14, "Gibraltar", "جبل طارق"),
    "GF": (-53.1, 3.9, "French Guiana", "غيانا الفرنسية"),
    "GP": (-61.55, 16.25, "Guadeloupe", "غوادلوب"),
    "MQ": (-61.0, 14.65, "Martinique", "مارتينيك"),
    "RE": (55.5, -21.1, "Réunion", "ريونيون"),
    "YT": (45.15, -12.8, "Mayotte", "مايوت"),
    "BQ": (-68.3, 12.2, "Caribbean Netherlands", "هولندا الكاريبية"),
    "SJ": (15.0, 78.0, "Svalbard and Jan Mayen", "سفالبارد ويان ماين"),
    "TK": (-171.85, -9.2, "Tokelau", "توكيلاو"),
    "CC": (96.85, -12.15, "Cocos (Keeling) Islands", "جزر كوكوس (كيلينغ)"),
    "UM": (-176.6, 28.2, "US Minor Outlying Islands", "جزر الولايات المتحدة الصغيرة النائية"),
    "BV": (3.4, -54.4, "Bouvet Island", "جزيرة بوفيه"),
}

TOLERANCE = 0.1      # degrees: simplification of the shapes
MIN_AREA = 0.04      # square degrees: smaller islands are dropped (a country keeps its largest piece)
LAND = "#E9EEEC"
BORDER = "#FFFFFF"


def iso_of(feature):
    iso = feature["iso_a2"]
    a3 = feature["adm0_a3"]
    if a3 in FIXUPS:
        return FIXUPS[a3]
    return iso if iso and len(iso) == 2 and iso.isalpha() else ""


def fmt(v):
    """One decimal, no trailing zeros, no leading zero: 12.0 -> 12, 0.5 -> .5, -0.5 -> -.5"""
    s = f"{v:.1f}".rstrip("0").rstrip(".")
    if s in ("", "-", "-0"):
        return "0"
    if s.startswith("0."):
        return s[1:]
    if s.startswith("-0."):
        return "-" + s[2:]
    return s


def ring_path(ring):
    pts = []
    for i in range(ring.GetPointCount()):
        lon, lat = ring.GetPoint(i)[:2]
        px, py = project(lon, lat)
        q = (round(px * 10), round(py * 10))
        if not pts or q != pts[-1]:
            pts.append(q)
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    if len(pts) < 3:
        return ""
    d = "M" + fmt(pts[0][0] / 10) + " " + fmt(pts[0][1] / 10) + "l"
    body = ""
    prev = pts[0]
    for q in pts[1:]:
        for v in ((q[0] - prev[0]) / 10, (q[1] - prev[1]) / 10):
            t = fmt(v)
            body += t if (not body or t.startswith("-")) else " " + t
        prev = q
    return d + body + "z"


def polygons_of(geom):
    t = geom.GetGeometryType() & 0xFF
    if t == ogr.wkbPolygon:
        yield geom
    elif t == ogr.wkbMultiPolygon or t == ogr.wkbGeometryCollection:
        for i in range(geom.GetGeometryCount()):
            yield from polygons_of(geom.GetGeometryRef(i))


def main():
    ds = ogr.Open(SRC)
    layer = ds.GetLayerByName("countries")
    shapes = {}     # iso -> list of simplified polygons
    names = {}      # iso -> (english, arabic, area of the biggest piece)
    labels = {}     # iso -> (lon, lat) of the biggest piece
    for f in layer:
        if f["continent"] == "Antarctica":
            continue
        iso = iso_of(f)
        geom = f.GetGeometryRef().Clone()
        polys = [p.Clone() for p in polygons_of(geom)]
        if not polys:
            continue
        polys.sort(key=lambda p: -p.GetArea())
        big = polys[0]
        keep = []
        for p in polys:
            if p is big or p.GetArea() >= MIN_AREA:
                s = p.SimplifyPreserveTopology(TOLERANCE)
                if s is not None and not s.IsEmpty():
                    keep.extend(polygons_of(s))
        key = iso or f["adm0_a3"]
        shapes.setdefault(key, []).extend(keep)
        if iso:
            area = big.GetArea()
            if iso not in names or area > names[iso][2]:
                pt = big.PointOnSurface()
                labels[iso] = (pt.GetX(), pt.GetY())
                en = f["name_long"] or f["name"]
                names[iso] = (en, f["name_ar"] or "", area)

    paths = []
    for key in sorted(shapes):
        d = ""
        for poly in shapes[key]:
            for i in range(poly.GetGeometryCount()):
                d += ring_path(poly.GetGeometryRef(i))
        if d:
            paths.append(f'<path id="c-{key}" d="{d}"/>')
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(WIDTH)}" height="{round(HEIGHT, 1):g}" '
        f'viewBox="0 0 {int(WIDTH)} {round(HEIGHT, 1):g}">'
        f'<g fill="{LAND}" stroke="{BORDER}" stroke-width=".5" stroke-linejoin="round" fill-rule="evenodd">'
        + "".join(paths) + "</g></svg>\n"
    )
    os.makedirs(OUT_DIR, exist_ok=True)
    svg_path = os.path.join(OUT_DIR, "world.svg")
    with open(svg_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(svg)

    countries = {}
    for iso, (lon, lat) in labels.items():
        x, y = project(lon, lat)
        countries[iso] = [round(x, 1), round(y, 1), names[iso][0], names[iso][1]]
    for iso, (lon, lat, en, ar) in EXTRA.items():
        if iso not in countries:
            x, y = project(lon, lat)
            countries[iso] = [round(x, 1), round(y, 1), en, ar]
    cj_path = os.path.join(OUT_DIR, "countries.json")
    with open(cj_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(dict(sorted(countries.items())), f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    print(f"world.svg {os.path.getsize(svg_path) / 1024:.1f} KB, {len(paths)} shapes; "
          f"countries.json {os.path.getsize(cj_path) / 1024:.1f} KB, {len(countries)} countries")


if __name__ == "__main__":
    main()
