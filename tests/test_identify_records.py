r"""IDENTIFY: what a feature becomes. Value maps, dates, numbers, links, files, aliases, hidden fields, NULL folding, long
values, untrusted text, area and length of a known polygon, photos and their limits, the HTML of a service, and that a
record holds no engine object.

Run:  engine\bin\python-qgis.bat tests\test_identify_records.py        (offscreen only)
"""
import math
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import identify_testlib as lib  # noqa: E402

lib.boot("en")
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()
from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer  # noqa: E402
from qgis.gui import QgsMapToolIdentify  # noqa: E402

from biruni.identify_ui import htmlclean, links, measures, photos, records, values  # noqa: E402

folder = lib.temp_folder()
png = lib.photo(folder, "site.png")
png2 = lib.photo(folder, "site2.png", rgb=(20, 120, 200))
layer = lib.parcels_layer(folder, photos=(png, png2, os.path.join(folder, "missing.png")))
QgsProject.instance().addMapLayer(layer)
feat = next(layer.getFeatures())
rec = records.vector_record(layer, feat, (30.0005, 30.0005), "EPSG:4326")
by_label = {r.label: r for r in rec.rows}
check({"ID", "Parcel name", "Use", "Built", "Price", "Link", "Doc", "Notes", "Owner ID", "Active"} <= set(by_label),
      f"a field without an alias is humanized ({sorted(by_label)})")
check(values.humanize("landUse") == "Land use" and values.humanize("OWNER_NAME") == "Owner name" and values.humanize("المالك_الحالي") == "المالك الحالي", "humanize: camel case, upper case, Arabic")

# ---- the values ---------------------------------------------------------------------------------------------------
check(rec.title == "Parcel 1042" or rec.title.startswith("Parcel"), f"title from the display expression ({rec.title!r})")
check(by_label["Parcel name"].text == "Parcel 1042", "the alias is the label")
check("name" not in by_label and "Name" not in by_label, "the field name is not shown when there is an alias")
check(by_label["Use"].text == "Residential", f"value map shows its description ({by_label['Use'].text!r})")
check(by_label["Built"].text == "12 March 2026" and by_label["Built"].kind == "date", "date as 12 March 2026")
check(by_label["Price"].text == "1,250.5" and by_label["Price"].kind == "number", "number as 1,250.5")
check(by_label["ID"].text == "1042" and by_label["Owner ID"].text == "7", "an identifier field is raw, with no thousands marks")
check(values.plain_row("population", "Population", 1234567, "int").text == "1,234,567", "a plain integer gets thousands marks")
check(by_label["Active"].text == "Yes", f"check box shows Yes ({by_label['Active'].text!r})")
check(by_label["Link"].kind == "link" and by_label["Link"].target == "https://example.com/p/1042", "http text is a link")
check(by_label["Doc"].kind == "path" and by_label["Doc"].text == "deed-1042.pdf", "an existing file is a path row by name")
check("Secret" not in by_label and "hidden value" not in [r.text for r in rec.rows], "hidden-widget field is skipped")
check("Empty" in rec.empty, "an empty field is folded into the empty list")
check("Photo" not in by_label, "the photo field is not a row (its files are the photos)")
check(len(rec.photos) == 2 and all(os.path.isfile(p) for p in rec.photos), f"two existing photos, the missing one dropped ({len(rec.photos)})")
long_row = by_label["Notes"]
check(len(long_row.text) == 1000, "a long value keeps its full text in the record")
shown, folded = values.fold(long_row.text)
check(folded and len(shown) <= values.LONG + 1, "a value over 400 characters is folded")
check(not values.fold("short")[1], "a short value is not folded")

# ---- untrusted text -----------------------------------------------------------------------------------------------
bad = values.plain_row("f", "F", "ab\u202ecd\x07ef\u2066gh<b>x</b>", "text")
check(bad.text == "abcdefgh<b>x</b>", f"bidi overrides and control marks removed, markup kept as text ({bad.text!r})")
check(values.plain_row("f", "F", "javascript:alert(1)").kind == "text", "javascript: is not a link")
check(values.plain_row("f", "F", "file:///C:/Windows/System32/calc.exe").kind == "text", "file: is not a link")
check(values.plain_row("f", "F", "data:text/html,<script>").kind == "text", "data: is not a link")
check(values.plain_row("f", "F", "  ") is None and values.plain_row("f", "F", None) is None, "blank and NULL are empty")
check(values.plain_row("f", "F", 0).text == "0", "zero is a value, not empty")
check(values.plain_row("f", "F", ["a", "b"]).text == "a, b", "a list reads as words")
check(values.plain_row("f", "F", {"k": 1}).text == '{"k": 1}', "a map reads as JSON text")

# ---- links and files ----------------------------------------------------------------------------------------------
check(links.safe_url("https://example.com/a?b=1") is not None and links.safe_url("mailto:a@b.co") is not None, "http, https and mailto are allowed")
for url in ("ftp://x.y/z", "javascript:1", "file:///C:/a", "data:text/plain,1", "http://", "https://exa mple.com", "\x01http://a.b"):
    check(links.safe_url(url) is None, f"refused: {url!r}")
exe = os.path.join(folder, "run.exe")
bat = os.path.join(folder, "run.bat")
lnk = os.path.join(folder, "x.lnk")
for path in (exe, bat, lnk):
    with open(path, "wb") as f:
        f.write(b"x")
check(links.is_openable_path(os.path.join(folder, "deed-1042.pdf")), "an existing pdf may open")
check(not any(links.is_openable_path(p) for p in (exe, bat, lnk)), "programs, scripts and shortcuts never open")
check(not links.is_openable_path(os.path.join(folder, "nothing.pdf")) and not links.is_openable_path(folder), "a missing file or a folder never opens")
check(links.open_path(exe) is False and links.open_url("javascript:1") is False, "the openers refuse by themselves")
check(values.plain_row("f", "F", exe).kind == "text", "a path to a program stays plain text")

# B3: allowlist of openable extensions, active/dangerous extensions refused, trailing dot refused
for ext in (".xll", ".rdp", ".iso", ".html", ".htm", ".svg", ".mht", ".xml", ".ps1xml"):
    p = os.path.join(folder, "sample" + ext)
    with open(p, "wb") as f:
        f.write(b"x")
    check(not links.is_openable_path(p), f"disallowed file type refused: {ext}")
for ext in (".pdf", ".jpg", ".dwg"):
    p = os.path.join(folder, "ok" + ext)
    with open(p, "wb") as f:
        f.write(b"x")
    check(links.is_openable_path(p), f"allowed file type accepted: {ext}")
rep = os.path.join(folder, "report.pdf")
with open(rep, "wb") as f:
    f.write(b"x")
check(links.is_openable_path(rep) and not links.is_openable_path(rep + "."), "trailing dot report.pdf. is refused")
check(not links.is_openable_path(rep + ":stream"), "alternate data stream report.pdf:stream is refused")

# ---- measures: a known polygon in degrees -------------------------------------------------------------------------
a, e2 = 6378137.0, 0.00669437999014
phi = math.radians(30.0005)
w = 1 - e2 * math.sin(phi) ** 2
M, N = a * (1 - e2) / w ** 1.5, a / math.sqrt(w)
dphi = dlam = math.radians(0.001)
want_area = M * dphi * N * math.cos(phi) * dlam
want_perimeter = 2 * (M * dphi + N * math.cos(phi) * dlam)
got = rec.measures
check(abs(got["area"] - want_area) / want_area < 0.001, f"area within 0.1% ({got['area']:.2f} m2 against {want_area:.2f})")
check(abs(got["perimeter"] - want_perimeter) / want_perimeter < 0.001, f"perimeter within 0.1% ({got['perimeter']:.2f} m against {want_perimeter:.2f})")
check(abs(got["lonlat"][0] - 30.0005) < 1e-6 and abs(got["lonlat"][1] - 30.0005) < 1e-6, "coordinates are the centre")
line = QgsGeometry.fromPolylineXY([QgsPointXY(30.0, 30.0), QgsPointXY(30.0, 30.001)])
mm = measures.of_geometry(line, "EPSG:4326")
want_len = M * dphi
check(abs(mm["length"] - want_len) / want_len < 0.001, f"line length within 0.1% ({mm['length']:.3f} m against {want_len:.3f})")
utm = measures.of_geometry(QgsGeometry.fromPolygonXY([[QgsPointXY(500000, 3320000), QgsPointXY(500100, 3320000), QgsPointXY(500100, 3320050), QgsPointXY(500000, 3320050), QgsPointXY(500000, 3320000)]]), "EPSG:32636")
check(abs(utm["area"] - 5000) / 5000 < 0.001 and abs(utm["perimeter"] - 300) / 300 < 0.001, f"a projected polygon gives metres ({utm['area']:.1f}, {utm['perimeter']:.1f})")
check(measures.of_geometry(None, "EPSG:4326") == {} and measures.of_geometry(QgsGeometry(), "EPSG:4326") == {}, "no geometry gives nothing, never an error")

# ---- no engine object in a record ---------------------------------------------------------------------------------
check(records.is_plain(rec), "a vector record holds only plain data")
check(not records.is_plain({"x": layer}) and not records.is_plain([feat]), "the plain check does catch an engine object")
check(isinstance(rec.wkb, bytes) and len(rec.wkb) > 20, "the shape is WKB bytes")

# ---- from identify results: order, paging, rasters, services -------------------------------------------------------
second = lib.parcels_layer(folder)
second.setName("Buildings")
QgsProject.instance().addMapLayer(second)
IR = QgsMapToolIdentify.IdentifyResult
res = [IR(layer, f, {}) for f in layer.getFeatures()] + [IR(second, f, {}) for f in second.getFeatures()]
recs, refs, total = records.from_results(res, active_id=second.id(), click=(30.0, 30.0), click_crs="EPSG:4326")
check([r.layer_name for r in recs] == ["Buildings", "Buildings", "Parcels", "Parcels"], "the selected layer comes first, then top down")
check(total == 4 and refs == [], "four results, none left over")
recs, refs, total = records.from_results(res, "", (30.0, 30.0), "EPSG:4326", limit=3)
check(len(recs) == 3 and len(refs) == 1 and total == 4, "above the limit the rest are references (layer id, feature id)")
check(refs[0][0] == second.id() and isinstance(refs[0][1], int), "a reference is two plain values")
more, left = records.more(refs, (30.0, 30.0), "EPSG:4326")
check(len(more) == 1 and left == [] and more[0].layer_name == "Buildings", "the next page is built from the references")
check(records.one(layer.id(), 999) is None and records.one("nope", 1) is None, "a feature or layer that is gone gives None")
check(all(records.is_plain(r) for r in recs) and records.is_plain(refs), "records and references are plain")
many = [IR(layer, f, {}) for f in layer.getFeatures()] * 30
recs, refs, total = records.from_results(many, "", (30.0, 30.0), "EPSG:4326")
check(len(recs) == 50 and len(refs) == 10 and total == 60, "60 results: 50 prepared and 10 to load")

try:
    import numpy as np
    from osgeo import gdal, osr

    tif = os.path.join(folder, "dem.tif")
    ds = gdal.GetDriverByName("GTiff").Create(tif, 4, 4, 2, gdal.GDT_Float32)
    ds.SetGeoTransform((30.0, 0.001, 0, 30.004, 0, -0.001))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    ds.SetProjection(srs.ExportToWkt())
    for b in (1, 2):
        ds.GetRasterBand(b).WriteArray(np.full((4, 4), 12.5 * b, dtype="float32"))
    ds = None
    from qgis.core import QgsRasterLayer

    raster = QgsRasterLayer(tif, "Elevation")
    QgsProject.instance().addMapLayer(raster)
    r_res = IR(raster, "Elevation", {"Band 1": "12.5", "Band 10": "3", "Band 2": "25"}, {})
    recs, _refs, _total = records.from_results([r_res], "", (30.002, 30.002), "EPSG:4326")
    rr = recs[0]
    check(rr.kind == "raster" and rr.fid == -1 and rr.shape == "", "a raster result is a values card with no feature")
    check([r.label for r in rr.rows] == ["Band 1", "Band 2", "Band 10"], f"bands in natural order ({[r.label for r in rr.rows]})")
    check(rr.rows[0].text == "12.5" and rr.rows[0].kind == "number", "band values are numbers")
    h_res = IR(raster, "Elevation", {"Feature info": "<html><head><title>t</title><script>alert(1)</script></head><body onload='x()'><b>Zone A</b><img src='http://evil.example/p.png' alt='map'><a href='javascript:alert(1)'>go</a><table><tr><td>k</td><td>v</td></tr></table></body></html>"}, {})
    h_res.mParams = {"contentType": "text/html"} if hasattr(h_res, "mParams") else None
    recs, _r, _t = records.from_results([h_res], "", (30.0, 30.0), "EPSG:4326")
    hr = recs[0]
    check(bool(hr.html) and "Zone A" in hr.html, "an HTML answer is kept as safe HTML")
    check(not any(bad in hr.html.lower() for bad in ("<script", "onload", "evil.example", "<img", "javascript:", "<head", "<title")),
          f"no script, no remote picture, no handler, no javascript link ({hr.html[:120]!r})")
    check(records.is_plain(rr) and records.is_plain(hr), "a values card is plain too")
except ImportError as e:
    print("SKIP raster tests:", e)

# ---- the HTML cleaner alone ---------------------------------------------------------------------------------------
dirty = '<div style="x" onclick="a()"><script>evil()</script><style>*{background:url(http://x)}</style><iframe src="http://x"></iframe><a href="https://ok.example/p" target=_blank>ok</a><a href="vbscript:x">bad</a><p>one<p>two<form><input value=1></form><svg onload=1></svg></div>'
clean = htmlclean.sanitize(dirty)
check("evil" not in clean and "background" not in clean and "iframe" not in clean and "<input" not in clean and "<svg" not in clean, f"dangerous tags gone with their content ({clean!r})")
check('href="https://ok.example/p"' in clean and "vbscript" not in clean and "target" not in clean and "onclick" not in clean and "style" not in clean, "only a safe address and no attributes survive")
check(htmlclean.looks_like_html("<table><tr><td>x</td></tr></table>") and not htmlclean.looks_like_html("a < b and c > d"), "HTML is told from plain text")
check(htmlclean.sanitize("1 < 2 & 3") == "1 &lt; 2 &amp; 3", "plain text with a bracket is escaped")

# ---- photos and their limits --------------------------------------------------------------------------------------
img = photos.decode(png)
check(not img.isNull() and max(img.width(), img.height()) == 320, f"a photo is decoded to 320 px on its long side ({img.width()}x{img.height()})")
old = photos.MAX_PIXELS
photos.MAX_PIXELS = 1000
check(photos.decode(png).isNull(), "a picture with too many pixels is refused")
photos.MAX_PIXELS = old
junk = os.path.join(folder, "junk.png")
with open(junk, "wb") as f:
    f.write(b"not a picture")
check(photos.decode(junk).isNull() and photos.decode(os.path.join(folder, "x.txt")).isNull(), "a broken or non-image file gives a null image")
big = os.path.join(folder, "big.png")
with open(big, "wb") as f:
    f.write(b"x" * 1024)
old = photos.MAX_FILE
photos.MAX_FILE = 100
check(photos.decode(big).isNull(), "a file over the size limit is not read")
photos.MAX_FILE = old
cache = photos.Cache(limit=img.sizeInBytes() * 3 + 10)
for i in range(6):
    cache.put(f"k{i}", img.copy())
check(len(cache) == 3 and cache.bytes() <= cache.limit, f"the cache keeps within its limit ({len(cache)} pictures)")
check(cache.get("k5") is not None and cache.get("k0") is None, "the oldest picture went first")
check(photos.CACHE_BYTES == 32 * 1024 * 1024 and photos.THUMB == 320 and photos.MAX_PHOTOS == 6, "limits: 32 MB, 320 px, 6 photos")

class _Fb:
    def isCanceled(self):
        return False


out = photos.decode_work([(photos.key_of(png), png), (photos.key_of(png2), png2)], _Fb())
check(len(out) == 2 and all(not im.isNull() for _k, im in out), "the job decodes a list of photos")

# a relation brings the photos of child features
from qgis.core import QgsRelation  # noqa: E402

child = QgsVectorLayer("Point?crs=EPSG:4326&field=parcel:integer&field=picture:string", "Pictures", "memory")
cf = QgsFeature(child.fields())
cf.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(30, 30)))
cf.setAttributes([1042, png2])
child.dataProvider().addFeatures([cf])
QgsProject.instance().addMapLayer(child)
rel = QgsRelation()
rel.setId("r1")
rel.setName("parcel pictures")
rel.setReferencingLayer(child.id())
rel.setReferencedLayer(layer.id())
rel.addFieldPair("parcel", "id")
QgsProject.instance().relationManager().addRelation(rel)
paths, _names = photos.collect(layer, next(layer.getFeatures()))
check(png2 in paths, "photos of child features of a relation are found")

# a network path in somebody's data is not even looked at: Windows would sign in to that computer by itself
far = (r"\\203.0.113.9\share\a.jpg", "//203.0.113.9/share/a.jpg", "file:////203.0.113.9/share/a.jpg", r"\/203.0.113.9\s\a.jpg")
check(all(links.resolve(p, [folder]) == "" for p in far), "a picture on an unknown server is never asked for")
check(links.resolve(r"\\Office\maps\a.jpg", [r"\\office\projects\north"]) == r"\\Office\maps\a.jpg",
      "on the project's own server it is")
check(links.is_runnable("a.exe.") and links.is_runnable("a.bat . ") and links.is_runnable("a.txt:b.exe")
      and not links.is_runnable("a.b.pdf"), "a program hidden behind a dot or a stream stays a program")

shutil.rmtree(folder, ignore_errors=True)
QgsProject.instance().clear()
raise SystemExit(done())
