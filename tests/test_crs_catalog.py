r"""The index of coordinate systems: what each way of asking finds first, ranking by place, favourites, names.

Run:  engine\bin\python-qgis.bat tests\test_crs_catalog.py
"""
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app/plugins"), str(ROOT / "app/python"), str(ROOT / "tests")]
from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("en")

from qgis.core import QgsCoordinateReferenceSystem as CRS  # noqa: E402

from biruni import i18n  # noqa: E402
from biruni.crs import catalog, favourites, names  # noqa: E402

check, done = testing.checker()
RIYADH, CAIRO, DAMMAM = (46.68, 24.71), (31.24, 30.04), (50.10, 26.43)

entries = catalog.load()
check(len(entries) > 6000 and len({e.code for e in entries}) == len(entries), f"the index holds {len(entries)} systems")
check(all(not e.code.startswith("IAU") for e in entries), "no systems of other planets")


def first(query, place=None, favs=()):
    found = catalog.search(query, place, favs)
    return found[0].code if found else None


def codes(query, place=None, favs=()):
    return [e.code for e in catalog.search(query, place, favs)]


for place in (None, RIYADH, CAIRO):
    check(first("أحمر", place) == "EPSG:22992", f"أحمر finds the Red Belt first ({place})")
    check(first("٢٢٩٩٢", place) == "EPSG:22992" and first("22992", place) == "EPSG:22992",
          f"22992 in either digits ({place})")
    check(first("السعودية", place) == "EPSG:9358", f"السعودية: the national frame first ({place}: "
                                                  f"{first('السعودية', place)})")
    check(first("Riyadh", place) == "EPSG:9358" and first("الرياض", place) == "EPSG:9358", f"Riyadh ({place})")
check(first("38N") == "EPSG:32638", "38N with no place: WGS 84 UTM 38 north")
check(first("38N", RIYADH) == "EPSG:9358", "38N at Riyadh: the Saudi frame of that zone")
check(first("المنطقة ٣٨", RIYADH) == "EPSG:9358", "المنطقة ٣٨")
check(first("utm 36n", CAIRO) == "EPSG:32636", "utm 36n at Cairo")
check(first("مصر") == "EPSG:22992", "مصر")
check(first("EPSG:4326") == "EPSG:4326", "a code with its authority")
check(first("عين العبد", RIYADH) == "EPSG:20438", "عين العبد at Riyadh")
check(codes("zzzz") == [], "nothing for nonsense")
check(catalog.search("") == [], "nothing for nothing")
check(first("عين العبد", DAMMAM) == "EPSG:20439", "عين العبد at Dammam: zone 39")
check(all(e.kind in catalog.HORIZONTAL for e in catalog.search("egm")) and
      any(e.kind == "vertical" for e in catalog.search("egm96", expert=True)), "height systems only for the expert")

near = [e.code for e in catalog.nearby(CAIRO)]
check(near[:2] == ["EPSG:22992", "EPSG:32636"], f"at Cairo: the Red Belt, then UTM 36 ({near[:3]})")
near = [e.code for e in catalog.nearby(RIYADH)]
check(near[0] == "EPSG:9358" and near.index("EPSG:32638") < near.index("EPSG:20438"),
      f"at Riyadh: the national frame, WGS 84 UTM, then the older one ({near[:6]})")
check([e.code for e in catalog.nearby(RIYADH, ["EPSG:20438"])][0] == "EPSG:20438", "a favourite comes first")
check(all(e.covers(RIYADH) for e in catalog.nearby(RIYADH)), "only systems made for the place")
check([e.code for e in catalog.nearby(None)] == ["EPSG:4326", "EPSG:3857"], "no place: the world's two")
e = catalog.by_code("epsg:22992")
check(e is not None and e.covers(CAIRO) and not e.covers(RIYADH), "an area of use holds its places only")
wide = catalog.Entry("X:1", "x", "projected", bounds=(170.0, -10.0, -170.0, 10.0))
check(wide.covers((175, 0)) and wide.covers((-175, 0)) and not wide.covers((0, 0)) and len(wide.rectangles()) == 2,
      "an area across the antimeridian")

for name, place in (("a WKT", CRS("EPSG:22992").toWkt()), ("a PROJ string", "+proj=utm +zone=38 +datum=WGS84"),
                    ("an ESRI code", "ESRI:102100")):
    check(catalog.parse_definition(place) is not None, f"{name} pasted becomes a system")
check(catalog.parse_definition("Riyadh") is None and catalog.parse_definition("22992") is None
      and catalog.parse_definition("PROJCS[broken") is None, "other text is not a definition")
custom = CRS.fromProj("+proj=tmerc +lat_0=0 +lon_0=31 +k=1 +x_0=500000 +y_0=0 +datum=WGS84 +units=m")
entry = catalog.entry_for(custom)
check(entry is not None and catalog.crs_of(entry.code) == custom, "a system without a code goes there and back")

# names
check(names.translated("Ain el Abd / UTM zone 38N", "projected") == "Ain el Abd, UTM zone 38 north", "UTM template")
check(names.translated("Egypt 1907 / Red Belt", "projected") == "Egypt 1907, Red Belt", "Egyptian belt")
check(names.translated("Amersfoort / RD New", "projected") is None, "an unknown name keeps its own")
i18n.init("ar")
names.EXTRA.clear()
names.EXTRA["ar"] = {"{datum}, {projection}": "{datum}، {projection}", "Red Belt": "الحزام الأحمر",
                     "Egypt 1907": "مصر 1907"}
i18n._strings.update(names.EXTRA["ar"])
catalog.reset()
check("الحزام الأحمر" in names.display("Egypt 1907 / Red Belt", "projected"), "the Arabic name")
check(names.display("Amersfoort / RD New", "projected").startswith(names.RLM + names.LRI), "a Latin name stays whole")
check(first("مصر 1907 الحزام الاحمر") == "EPSG:22992", "found by its translated name")
i18n.init("en")
names.EXTRA.clear()
catalog.reset()
catalog.load()
names.EXTRA.update({"tr": {"Red Belt": "Kırmızı Kuşak", "Egypt 1907": "Mısır 1907",
                           "{datum}, {projection}": "{datum}, {projection}"}})
catalog.reset()
check(first("kirmizi kusak") == "EPSG:22992", "a name of another language of Biruni is found too")
names.EXTRA.clear()
catalog.reset()

# speed: after the first use, every answer well inside half a second
catalog.load()
catalog.cities()
catalog.countries()
start = time.perf_counter()
for query in ("أحمر", "38N", "Riyadh", "السعودية", "utm", "22"):
    catalog.search(query, RIYADH)
catalog.nearby(RIYADH)
spent = (time.perf_counter() - start) / 7
check(spent < 0.2, f"an answer takes {spent * 1000:.0f} ms")

# favourites: kept, exported, imported without losing any
for code in favourites.load():
    favourites.toggle(code)
check(favourites.toggle("EPSG:22992") and favourites.is_favourite("EPSG:22992"), "a star sets a favourite")
with tempfile.TemporaryDirectory() as folder:
    path = os.path.join(folder, "f.json")
    check(favourites.export(path) == 1, "the list is written to a file")
    favourites.toggle("EPSG:22992")
    favourites.toggle("EPSG:9358")
    check(favourites.import_file(path) == 1 and favourites.load() == ["EPSG:9358", "EPSG:22992"],
          "a file adds to the list and takes nothing away")
    for text in ("not json", '{"codes": ["EPSG:1"]}', "[1]"):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        try:
            favourites.import_file(path)
            check(False, f"a wrong file is refused: {text}")
        except ValueError:
            check(True, f"a wrong file is refused: {text}")
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"format": "biruni-crs-favourites", "codes": [5, "nonsense", "EPSG:999999", "EPSG:4326"]}')
    check(favourites.import_file(path) == 1 and "EPSG:4326" in favourites.load(), "unknown codes are left out")

sys.exit(done())
