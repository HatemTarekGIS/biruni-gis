"""Map Studio: the written scale, the data credits, what «Fix all» may touch and colours by meaning.

Run:  engine\\bin\\python-qgis.bat tests\\test_map_fixes.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from qgis.core import (QgsApplication, QgsCategorizedSymbolRenderer, QgsCoordinateReferenceSystem,  # noqa: E402
                       QgsFeature, QgsFillSymbol, QgsGeometry, QgsLayout, QgsLayoutItemLabel, QgsLayoutItemMap,
                       QgsProject, QgsRectangle, QgsRendererCategory, QgsVectorLayer)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()

app = QgsApplication([], True)
app.initQgis()
from biruni.map_studio import auto_layout, doctor, palettes  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


P = QgsProject.instance()
P.setCrs(QgsCoordinateReferenceSystem("EPSG:32638"))


def mem(name):
    lyr = QgsVectorLayer("Polygon?crs=EPSG:32638&field=kind:string", name, "memory")
    feats = []
    for i, kind in enumerate(("سكني", "حدائق", "تجاري")):
        f = QgsFeature(lyr.fields())
        x = 600000 + i * 60
        f.setGeometry(QgsGeometry.fromWkt(f"POLYGON(({x} 2700000,{x + 50} 2700000,{x + 50} 2700050,{x} 2700000))"))
        f.setAttributes([kind])
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    P.addMapLayer(lyr)
    return lyr


def page(layers, *texts):
    lay = QgsLayout(P)
    lay.initializeDefaults()
    mp = QgsLayoutItemMap(lay)
    mp.setRect(0, 0, 200, 150)
    lay.addLayoutItem(mp)
    mp.setCrs(P.crs())
    mp.setLayers(layers)
    mp.setExtent(QgsRectangle(599900, 2699900, 600300, 2700200))
    mp.setScale(500)
    labels = []
    for i, text in enumerate(texts):
        lab = QgsLayoutItemLabel(lay)
        lab.setText(text)
        lay.addLayoutItem(lab)
        lab.setRect(0, 0, 60, 12)
        labels.append(lab)
    return lay, labels


def found(lay, what):
    return [f for f in doctor.check(lay, "print") if f.id == what]


parcels = mem("parcels")

# ---- the written scale (L23-1) ----------------------------------------------------------------------------------
for text in ("Scale 1:500\n2026-12-24", "Scale 1:500 2026", "مقياس 1 : ٥٠٠\n١٢", "1:500, 12 plots", "1:500.2026"):
    lay, _ = page([parcels], text)
    check(not found(lay, "scale-text"), f"the right scale is not read past the number: {text!r} "
          f"{[f.detail for f in found(lay, 'scale-text')]}")
for text, fixed in (("Scale 1:2,500\n2026-12-24", "Scale 1:500\n2026-12-24"),
                    ("1:2 500 — sheet 3", "1:500 — sheet 3"), ("مقياس ١:٢٥٠٠ / 2026", "مقياس 1:500 / 2026")):
    lay, labs = page([parcels], text)
    hit = found(lay, "scale-text")
    if hit:
        doctor.fix(lay, hit[0])
    check(bool(hit) and labs[0].text() == fixed, f"wrong scale fixed, the rest stays: {labs[0].text()!r}")

# ---- data credits (L23-2) ---------------------------------------------------------------------------------------
survey = mem("cartografia_lotes")
drive = mem("Lots - Google Drive copy")
check(auto_layout.credits([survey, drive]) == [], f"no credit from words in a name: {auto_layout.credits([survey, drive])}")
lay, _ = page([survey, drive])
check(not found(lay, "credits"), "no missing-credit error for a survey layer")


class Fake:
    """A web layer as the credit rules see it (nothing is fetched)."""

    def __init__(self, source, name="base"):
        self._s, self._n = source, name

    def source(self):
        return self._s

    def name(self):
        return self._n

    def serverProperties(self):
        return parcels.serverProperties()

    def metadata(self):
        return parcels.metadata()


for url, want in (("type=xyz&url=https%3A%2F%2Ftile.openstreetmap.org%2F%7Bz%7D", "OpenStreetMap"),
                  ("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds", "Google"),
                  ("type=xyz&url=https://{s}.basemaps.cartocdn.com/light_all/{z}.png", "CARTO"),
                  ("url=https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery", "Esri")):
    got = auto_layout.credits([Fake(url)])
    check(len(got) == 1 and want in got[0], f"{want} credited from its address: {got}")
check(auto_layout.credits([Fake("url=https://docs.google.com/spreadsheets/x.csv")]) == [],
      "a sheet on Google Drive is not Google's map")

owned = mem("plots")
md = owned.metadata()
md.setRights(["© Amanah of Riyadh"])
owned.setMetadata(md)
lay, _ = page([owned], "© Somebody Else 2026")
hit = found(lay, "credits")
check(bool(hit) and "Amanah" in hit[0].detail, "another «©» on the page does not silence a missing credit")
lay, _ = page([owned], "Data © Amanah of Riyadh")
check(not found(lay, "credits"), "the credit written on the page counts")

# ---- «Fix all» leaves the layers' own style alone (L23-3) -------------------------------------------------------
red = QgsFillSymbol.createSimple({"color": "#D62728"})
green = QgsFillSymbol.createSimple({"color": "#2CA02C"})
parcels.setRenderer(QgsCategorizedSymbolRenderer("kind", [QgsRendererCategory("سكني", red, "a"),
                                                          QgsRendererCategory("حدائق", green, "b")]))
colours = [c.symbol().color().name() for c in parcels.renderer().categories()]
lay, _ = page([parcels], "Lorem ipsum")
all_found = doctor.check(lay, "print")
blind = [f for f in all_found if f.id == "colour-blind"]
check(bool(blind) and doctor.changes_layers(blind[0]), "the colour finding is known to change the layer")
done = doctor.fix_all(lay, all_found, "print", layers=False)
check([c.symbol().color().name() for c in parcels.renderer().categories()] == colours, "Fix all keeps the colours")
check(bool(done), f"Fix all still fixes the page and says so: {done}")

# ---- colours by meaning (L23-5) ---------------------------------------------------------------------------------
cases = {"Small farm": "agriculture", "Small industrial": "industrial", "Research center": None,
         "Workshop": None, "Shops": "commercial", "Shopping mall": "commercial", "Sea": "water",
         "Residential": "residential", "R-Residential": "residential", "Seating area": None,
         "Railway": "transport", "Waterway": "water", "Farmland": "agriculture", "Lakes": "water",
         "Car parking": "transport", "Parks": "green", "Parkland": "green", "Commercial_Area": "commercial",
         "bare_land": "vacant", "المحلات التجارية": "commercial", "warehouses": "industrial"}
wrong = {k: palettes.classify(k) for k, v in cases.items() if palettes.classify(k) != v}
check(not wrong, f"English words are matched as words: {wrong}")

print("ALL PASS" if not failures else f"{len(failures)} FAILURE(S)")
sys.stdout.flush()
os._exit(1 if failures else 0)
