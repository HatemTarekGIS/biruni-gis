"""«New Layer»: one window for the project's GeoPackage, another one, a Shapefile or memory; nothing is written over."""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
from biruni.ui_kit import testing  # noqa: E402

testing.boot("ar")
from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsWkbTypes  # noqa: E402

from biruni import new_layer as nl  # noqa: E402

check, done = testing.checker()
plugin = testing.FakePlugin("dark" if "dark" in sys.argv else "light")
root = tempfile.mkdtemp()
prj = QgsProject.instance()
utm = QgsCoordinateReferenceSystem("EPSG:32636")
prj.setCrs(utm)


def refused(*a, **k):
    try:
        nl.create(*a, **k)
    except nl.Refused as e:
        return str(e)
    return ""


d = nl.NewLayerDialog(plugin)
check(d.place.findData("project") < 0 and not d.go.isEnabled(), "a map not saved yet: no project file to keep it in, and no name yet")
check([n for n, _k in d.spec()] == ["الاسم", "ملاحظات"], "two fields to start with, in Arabic")

prj.write(os.path.join(root, "حي النور.qgz"))
d = nl.NewLayerDialog(plugin, "gpkg")
check(d.place.currentData() == "project" and d.browse.isHidden() and "حي النور.gpkg" in d.file.text(),
      "a saved map: its own GeoPackage first, and the file is written under it")
d.name.setText("المباني")
d.add_field("الارتفاع", "decimal")
check(d.go.isEnabled(), "a name is enough")
testing.pump(80)
if os.environ.get("SHOT"):
    testing.grab(d, os.environ["SHOT"])
d._create()
a = d.created
check(a is not None and a.isValid() and a.providerType() == "ogr" and a.crs() == utm
      and a.geometryType().name == "Polygon" and [f.name() for f in a.fields()][-3:] == ["الاسم", "ملاحظات", "الارتفاع"],
      "the layer is in the project's GeoPackage, with its fields and coordinate system")
b = nl.create("المباني", "Point", utm, [("n", "integer")], "project")
check(b.source() != a.source() and a.isValid() and a.fields().count() == 4, "the same name again makes a second layer, the first stays")

shp = os.path.join(root, "roads.shp")
c = nl.create("Roads", "MultiLineString", utm, [("width", "decimal"), ("مرصوف", "boolean")], "shp", shp, heights=True)
check(c.isValid() and QgsWkbTypes.hasZ(c.wkbType()) and c.fields().count() == 2 and os.path.isfile(shp), "a Shapefile with heights")
before = os.path.getsize(shp[:-3] + "dbf")
check(refused("Roads", "Point", utm, [], "shp", shp) and os.path.getsize(shp[:-3] + "dbf") == before, "an existing Shapefile is never written over")
check(bool(refused("x", "Point", utm, [("a long field name", "text")], "shp", os.path.join(root, "y.shp"))), "a name a Shapefile would cut is told")
check(bool(refused("x", "Point", utm, [("a", "text"), ("A", "text")])) and bool(refused("x", "Point", utm, [("", "text")]))
      and bool(refused(" ", "Point", utm, [])) and bool(refused("x", "Point", utm, [("fid", "text")])), "doubled, empty and reserved names are refused")
t = nl.create("مؤقتة", "Point", utm, [("n", "date")], "temp")
check(t.providerType() == "memory" and t.startEditing(), "a temporary layer takes edits")
t.rollBack()

d = nl.NewLayerDialog(plugin, "shp")
d.name.setText("x")
d._create()
check(d.created is None and not d.warn.isHidden(), "no file chosen: the window says so and stays")
d.table.cellWidget(0, 2).click()
check(d.table.rowCount() == 1, "a field goes with its button")
d.refresh_theme()
prj.clear()
testing.gc_storm()
sys.exit(done())
