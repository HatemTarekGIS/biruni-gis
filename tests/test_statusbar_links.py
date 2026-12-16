import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app/plugins"), str(ROOT / "app/python")]
from biruni.ui_kit import testing

app = testing.boot()
from qgis.core import QgsCoordinateReferenceSystem
from biruni.statusbar import links

check, done = testing.checker()
crs = QgsCoordinateReferenceSystem("EPSG:4326")
for spelling in (
        "30,31", "30.000000, 31.000000", "30 31", "30;31", "(30,31)", "٣٠،٣١",
        "30°00'00\"N 31°00'00\"E", "30°N,31°E", "geo:30,31", "GEO:30,31;u=50",
        "https://maps.google.com/?q=30,31", "https://google.com/maps?q=30%2C31",
        "https://maps.google.com/?q=loc:30,31", "?ll=30,31", "&ll=30,31",
        "https://maps.apple.com/?ll=30,31&q=Here", "https://www.bing.com/maps?cp=30~31",
        "?cp=30%7E31", "https://openstreetmap.org/?mlat=30&mlon=31", "?mlon=31&mlat=30",
        "https://google.com/maps/place/30,31", "!3d30!4d31", "@25,22,10z/data=!3d30!4d31",
        "https://maps.google.com/?query=30,31", "?destination=30,31", "?daddr=30,31",
        "https://maps.google.com/@30,31,14z", "@30,31,14.5z", "#map=14/30/31",
        "https://openstreetmap.org/?mlat=30&mlon=31#map=14/25/28"):
    point, error = links.destination(spelling, crs)
    z = 14.5 if "14.5z" in spelling else 14 if "14z" in spelling or "#map=14" in spelling else None
    check(point == (31, 30, z), spelling)
check(links.parse_map_link("@-30.5,-31.75,9z") == (-31.75, -30.5, 9), "western and southern hemispheres")
for link in ("https://maps.app.goo.gl/Ab2", "https://goo.gl/maps/abc", "https://osm.org/go/XYZ"):
    check(links.destination(link, crs) == (None, links.SHORT), "short link advice")
for text in ("geo:91,0", "#map=12/30/181", "a" * 1000000, "1" + " " * 1900 + "1x", "https://example.org/30/31"):
    check(links.destination(text, crs) == (None, links.INVALID), "invalid or hostile input")
projected = QgsCoordinateReferenceSystem("EPSG:3857")
point, _ = links.destination("3450904.21 3503549.84", projected)
check(point and abs(point[0]-31) < .001 and abs(point[1]-30) < .001, "plain project coordinates")
raise SystemExit(done())
