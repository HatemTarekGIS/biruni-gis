"""A column the user marked personal never leaves: every publisher writes its file and the bytes are searched, inside
gzip, zip, PMTiles, GeoPackage and base64 too. Also: the marks stay, are kept per layer and column, and dashboards and
publish choices saved by older versions keep theirs.

Run:  engine\\bin\\python-qgis.bat tests\\test_published_fields.py
"""
import base64
import gzip
import io
import json
import os
import re
import sys
import tempfile
import zipfile
import zlib

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from qgis.core import (QgsApplication, QgsCategorizedSymbolRenderer, QgsFeature, QgsGeometry, QgsPalLayerSettings,
                       QgsProject, QgsRendererCategory, QgsSymbol, QgsVectorLayer, QgsVectorLayerSimpleLabeling)
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import Qt

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins"))
app = QgsApplication([], True)
app.initQgis()
from biruni import i18n  # noqa: E402

i18n._lang = "en"
from biruni.dashboard import data, model, private_note, pub_build, pub_pack  # noqa: E402
from biruni.diwan.store import Diwan  # noqa: E402
from biruni.fingerprint import core, disclose, proof, totals  # noqa: E402
from biruni.live_share.scope import Scope, ScopeDialog  # noqa: E402
from biruni.live_share.share import MapService  # noqa: E402
from biruni.mapservice import core as ms_core  # noqa: E402
from biruni.pubmap import build as pubmap, pack  # noqa: E402
from biruni.share import columns, sales_map  # noqa: E402
from biruni.share.kml_tour import build_tour_kml  # noqa: E402
from biruni.share.kmz import export_kmz  # noqa: E402
from biruni.share.pages_publish import publish_site  # noqa: E402
from biruni.share.review import export_review_page  # noqa: E402
from biruni.share.webmap import export_web_map  # noqa: E402
from biruni.share.widgets import LayerColumns  # noqa: E402

bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print("PASS" if ok else "FAIL", what)


MARK = "ZQMARK"                       # in every value and in the alias of the marked column
B64 = re.compile(rb"[A-Za-z0-9+/]{32,}={0,2}")


def holds(blob, word=MARK, depth=0):
    """word anywhere in blob: as it is, in UTF-16, or inside anything gzipped, zipped or base64 in it."""
    if word.encode() in blob or word.encode("utf-16-le") in blob:
        return True
    if depth > 3:
        return False
    if blob[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                if any(holds(z.read(n), word, depth + 1) for n in z.namelist()):
                    return True
        except zipfile.BadZipFile:
            pass
    at = blob.find(b"\x1f\x8b\x08")        # PMTiles directories and tiles, .json.gz parts, GeoPackage blobs
    while at >= 0:
        try:
            if holds(zlib.decompressobj(31).decompress(blob[at:]), word, depth + 1):
                return True
        except zlib.error:
            pass
        at = blob.find(b"\x1f\x8b\x08", at + 1)
    for m in B64.finditer(blob):
        s = m.group()
        try:
            if holds(base64.b64decode(s[:len(s) // 4 * 4]), word, depth + 1):
                return True
        except ValueError:
            pass
    return False


def files(path):
    if os.path.isfile(path):
        return [path]
    return [os.path.join(r, n) for r, _d, ns in os.walk(path) for n in ns]


def clean(*paths, word=MARK):
    found = [p for path in paths for p in files(path) if holds(open(p, "rb").read(), word)]
    return not found and any(files(p) for p in paths)


def never(name, *paths):
    check(clean(*paths), f"{name}: the marked column is nowhere in the files")


check(holds(gzip.compress(b"x ZQMARK y")) and holds(base64.b64encode(b"." * 30 + b"ZQMARK" + b"." * 30)),
      "the search itself looks inside gzip and base64")

tmp = tempfile.mkdtemp(prefix="biruni_published_")
prj = QgsProject.instance()


def plots(name="plots"):
    lyr = QgsVectorLayer("Polygon?crs=EPSG:3857&field=no:string&field=use:string&field=secret:string&field=price:double"
                         "&field=code:double", name, "memory")
    for i in range(6):
        f = QgsFeature(lyr.fields())
        x = 4000000 + i * 40
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} 2800000,{x + 30} 2800000,{x + 30} 2800030,{x} 2800000))"))
        f.setAttributes([str(i + 1), "house", f"{MARK}{i}", 1000.0 + i, 770000.0 + i])
        lyr.dataProvider().addFeatures([f])
    lyr.updateExtents()
    lyr.setFieldAlias(2, MARK + " alias")
    st = QgsPalLayerSettings()
    st.fieldName = "secret"
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(st))
    lyr.setLabelsEnabled(True)
    lyr.setDisplayExpression('"secret"')
    lyr.setRenderer(QgsCategorizedSymbolRenderer("secret", [
        QgsRendererCategory(f"{MARK}{i}", QgsSymbol.defaultSymbol(lyr.geometryType()), f"{MARK} {i}")
        for i in range(6)]))
    return prj.addMapLayer(lyr)


lyr = plots()
names = lyr.fields().names()
check(columns.published_fields(lyr, None) == names, "with no mark and no choice, every column is published")
columns.set_marks(lyr, {"secret": True})
check(columns.published_fields(lyr, None) == columns.published_fields(lyr, names) ==
      ["no", "use", "price", "code"], "a marked column is not published, chosen or not")
labels, legend, notes = columns.limits(lyr, names)
check(not labels and not legend and len(notes) == 2, "nor its labels and legend texts")
every = {lyr.id(): names}       # what a caller asks for: everything, the marked column too

# ---- the pickers -------------------------------------------------------------------------------------------------
pick = LayerColumns()
item = next(pick.topLevelItem(0).child(k) for k in range(pick.topLevelItem(0).childCount())
            if pick.topLevelItem(0).child(k).data(0, pick.ID) == "secret")
check(item.isDisabled() and item.checkState(0) == Qt.CheckState.Unchecked, "the column picker cannot tick it")
check("secret" in pick.hidden()[lyr.id()], "the map service is told to leave it out")

# ---- one publisher after another ---------------------------------------------------------------------------------
p = os.path.join(tmp, "web.html")
export_web_map([lyr], p, "Map", options={"fields": every})
never("web map", p)
p = os.path.join(tmp, "web_all.html")
export_web_map([lyr], p, "Map")
never("web map with no choice", p)

p = os.path.join(tmp, "review.html")
export_review_page([lyr], p, "Review", options={"fields": every})
never("send for review", p)
p = os.path.join(tmp, "review_unticked.html")
export_review_page([lyr], p, "Review", options={"fields": {lyr.id(): ["no"]}})
src = open(p, encoding="utf-8").read()
check('"fields":["no"]' in src and "house" not in src and "770000" not in src,
      "send for review publishes only the ticked columns")

p, _n = export_kmz([lyr], os.path.join(tmp, "map.kmz"), prj, every)
never("KMZ", p)
p = os.path.join(tmp, "tour.kml")
with open(p, "w", encoding="utf-8") as f:
    f.write(build_tour_kml([lyr], "Tour"))
never("KML tour", p)

for mode in ("inline", "tiles"):
    out = os.path.join(tmp, "site_" + mode)
    publish_site([lyr], out, "Site", mode=mode, fields=every)
    never(f"website ({mode})", out)

KEY, MID, SEED = bytes(range(32)), "A" * 22, b"\x05" * 32
res = pubmap.build([lyr], every, "Map", KEY, MID, 1, seed=SEED)
index, parts = pack.unpack(res["data"], KEY)
check(not holds(json.dumps(index).encode()) and not any(holds(v) for v in parts.values()),
      "Publish My Map: the marked column is nowhere in the sealed file")

d = ms_core._collect(lyr, prj, pick.hidden())
check(not holds(json.dumps([d["full"], d["tiles"], d["fields"]]).encode()), "map service: not in what it serves")

canvas = QgsMapCanvas()
canvas.setDestinationCrs(lyr.crs())
canvas.setLayers([lyr])
canvas.resize(400, 400)
canvas.setExtent(lyr.extent())


class Server:
    version, stopping = 1, False

    def bump(self):
        pass


for what, scope in (("live share with no choice", Scope()), ("live share with every column chosen", Scope(every))):
    scope.save()
    m = MapService(canvas, Server())
    got = m.identify(4000028, 2800002, 5)
    check(got["features"] and not holds(json.dumps(got).encode()), f"{what}: a tap tells nothing of it")
    check(m.scope.overrides([lyr]), f"{what}: and its labels are not drawn")
Scope().save()
dlg = ScopeDialog(canvas, [0, 0, 1, 1])
top = dlg.tree.topLevelItem(0)
check(all(top.child(k).isDisabled() for k in range(top.childCount()) if top.child(k).data(0, Qt.ItemDataRole.UserRole)
          == "secret") and "secret" not in dlg.scope().layers[lyr.id()], "live share: the choice window cannot tick it")

# the signed exports
doc, keep, shown = disclose.share(lyr, [])
p = os.path.join(tmp, "shared.gpkg")
disclose.write(lyr, doc, keep, shown, p)
never("shared copy", p)
area = QgsGeometry.fromWkt("POLYGON((3999000 2799000,4000100 2799000,4000100 2801000,3999000 2801000,3999000 2799000))")
try:
    proof.prove(lyr, area, 0.05)
    check(False, "area proof: refused, it would show the column")
except core.FingerprintError as e:
    check(str(e) == "personal", "area proof: refused, it would show the column")
columns.set_marks(lyr, {"secret": True, "code": True})
try:
    totals.prove_totals(lyr, area, 0.05)
    check(False, "totals proof: refused for a marked number")
except core.FingerprintError as e:
    check(str(e) == "personal", "totals proof: refused for a marked number")
columns.set_marks(lyr, {"code": None})
check(totals.prove_totals(lyr, area, 0.05)["features"] == 6, "totals proof: made when no marked number is in it")

# Diwan
gpkg = os.path.join(tmp, "diwan.gpkg")
export_target = os.path.join(tmp, "copy")
os.makedirs(export_target)
from qgis.core import QgsVectorFileWriter  # noqa: E402

o = QgsVectorFileWriter.SaveVectorOptions()
o.driverName, o.layerName = "GPKG", "plots"
QgsVectorFileWriter.writeAsVectorFormatV3(lyr, gpkg, prj.transformContext(), o)
with Diwan(gpkg) as dw:
    dw.enable(who="t")
    n = dw.export("plots", os.path.join(export_target, "plots.gpkg"), leave_out=columns.marked(lyr))
    check(n == 6, "Diwan export writes every feature")
    never("Diwan export", export_target)
    plan = dw.plan_bring_back("plots", os.path.join(export_target, "plots.gpkg"))
    check(not plan.sets and not plan.dels and not plan.adds,
          f"and bringing it back changes nothing {plan.counts}")

# sales page
args = dict(number_field="no", price_field="price")
for bad_args in (dict(args, notes_field="secret"), dict(args, status_field="secret"),
                 dict(args, number_field="secret")):
    p = os.path.join(tmp, "refused.html")
    try:
        sales_map.export_sales_map(lyr, p, **bad_args)
        check(False, "sales page: a marked column is refused")
    except ValueError:
        check(not os.path.exists(p), "sales page: a marked column is refused, nothing written")
p = os.path.join(tmp, "sales", "s.html")
os.makedirs(os.path.dirname(p))
sales_map.export_sales_map(lyr, p, editor=True, **args)
never("sales page and editor copy", os.path.dirname(p))
p = os.path.join(tmp, "sales", "n.html")
r = sales_map.export_sales_map(lyr, p, number_field="no", notes_field="use", editor=True)
check("house" not in open(p, encoding="utf-8").read() and "house" in open(r.editor_path, encoding="utf-8").read(),
      "the notes go to the editor copy, not to buyers")
r = sales_map.export_sales_map(lyr, p, number_field="no", notes_field="use", show_notes=True)
check("house" in open(p, encoding="utf-8").read(), "unless the user says to show them")

# ---- dashboards ----------------------------------------------------------------------------------------------------
D = model.blank("Dash")


def W(wid, kind, **k):
    return dict({"id": wid, "type": kind, "title": "title " + wid, "x": 0, "y": 0, "w": 3, "h": 2, "source": "s1"}, **k)


D.update({"id": "d_x", "sources": {"s1": {"layer": lyr.id(), "filter": ""}},
          "filters": [{"id": "f1", "source": "s1", "field": "secret", "label": "Who"}],
          "widgets": [W("who", "bar", measure={"op": "count"}, group={"field": "secret"}),
                      W("sneaky", "kpi", measure={"op": "count", "where": "attribute(@feature,'sec'||'ret') <> ''"}),
                      W("all", "kpi", measure={"op": "count"}),
                      W("table", "table", options={"fields": ["no", "secret"]}),
                      W("map", "map", options={"layers": [{"source": "s1", "label": "secret", "popup": ["no", "secret"],
                                                           "style": {"kind": "layer"}}]}),
                      W("flt", "filter", options={"filter": "f1"})]})
comp = data.Computer(D, prj)
got = comp.compute(card=None)
check("who" not in got["widgets"] and "sneaky" not in got["widgets"] and "all" in got["widgets"],
      f"this PC: widgets built on the column are gone ({sorted(got['widgets'])})")
check(not holds(json.dumps([got, model.for_card(D, None, prj)], default=str).encode()),
      "this PC and its cards: nothing of the column in the numbers or the definition")
check(comp.effective_filters(None, {"f1": [MARK + "1"]}) == {}, "a filter on it is not applied")
card = {"id": "c1", "widgets": "*", "hide": []}
check(not holds(json.dumps([comp.compute(card=card), comp.explain("map", "L0:1", card)], default=str).encode()),
      "a card: nothing of it, also behind a feature")
note = private_note.news(D, prj)
check("title who" in note and "title sneaky" in note and private_note.news(D, prj) == "",
      "the widgets that disappeared are named once")

res = pub_build.build(D, KEY, SEED, "d_x", 1, project=prj, include=[model.private_key("s1", "secret"), "secret"])
_idx, parts = pub_pack.unpack_dashboard(res["data"], KEY)
check(not any(holds(v) for v in parts.values()) and not holds(res["data"]),
      "published dashboard: not there even when the choice names it")

# an older version's dashboard: its list of personal columns still counts, without any mark
columns.set_marks(lyr, {"secret": None})
D["private"] = {"s1": ["secret"]}
got = data.Computer(D, prj).compute(card=None)
check("who" not in got["widgets"] and not holds(json.dumps(got, default=str).encode()),
      "a saved dashboard keeps its list of personal columns")
_i, parts = pub_pack.unpack_dashboard(pub_build.build(D, KEY, SEED, "d_x", 2, project=prj)["data"], KEY)
check(not any(holds(v) for v in parts.values()), "and does not publish them unless ticked")
_i, parts = pub_pack.unpack_dashboard(pub_build.build(D, KEY, SEED, "d_x", 3, project=prj, include=["secret"])["data"],
                                      KEY)
check(any(holds(v) for v in parts.values()), "a choice stored by an older version still sends its column")
columns.set_marks(lyr, {"secret": False})
check(model.private_of(D, prj) == {}, "marked as not personal since: the old list no longer holds it")
del D["private"]

# one column of one source
a, b = plots("a"), plots("b")
for x in (a, b):
    x.dataProvider().changeAttributeValues({f.id(): {2: f"05{x.name()}0000000{f.id()}"} for f in x.getFeatures()})
    x.startEditing()
    x.renameAttribute(2, "phone")
    x.commitChanges()
E = {"sources": {"sa": {"layer": a.id()}, "sb": {"layer": b.id()}}}


def allowed(include):
    return {s["sid"]: next(c["allowed"] for c in s["fields"] if c["name"] == "phone")
            for s in pub_build.source_fields(E, prj, include)}


check(allowed([model.private_key("sa", "phone")]) == {"sa": True, "sb": False},
      "ticking a personal column takes it from that layer only")

# the marks are saved with the project
columns.set_marks(a, {"use": True, "phone": False})
path = os.path.join(tmp, "p.qgz")
aid = a.id()
prj.write(path)
prj.clear()
prj.read(path)
a = prj.mapLayer(aid)
check(a is not None and columns.marks(a) == {"use": True, "phone": False}, "the marks come back with the project")
prj.clear()
print("FAILED" if bad else "ok", bad)
sys.stdout.flush()
os._exit(1 if bad else 0)
