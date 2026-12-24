r"""What the Data Charter and Field Rules must not lose: subtype rules, rules of a renamed field, lists and labels
nobody touched, the user's widgets and symbols, another project's linked choices. Drives the real windows.

Run:  engine\bin\python-qgis.bat tests\test_charter_keeps.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import (QgsApplication, QgsCategorizedSymbolRenderer, QgsDefaultValue,  # noqa: E402
                       QgsEditorWidgetSetup, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
                       QgsRendererCategory, QgsSymbol, QgsVectorFileWriter, QgsVectorLayer, QgsVectorLayerUtils)

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()
from qgis.gui import QgsGui, QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor  # noqa: E402
from qgis.PyQt.QtWidgets import QCheckBox, QMainWindow  # noqa: E402

QgsGui.editorWidgetRegistry().initEditors()

from biruni import i18n, rules  # noqa: E402

i18n.init("en_US")
from biruni.charter import apply as ca  # noqa: E402
from biruni.charter import dialog as cw  # noqa: E402
from biruni.charter import health as ch  # noqa: E402
from biruni.charter import model as cm  # noqa: E402
from biruni.theme import TOKENS  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


class Bar:
    def __getattr__(self, name):
        return lambda *a, **k: None


class Iface:
    def __init__(self):
        self.mw = QMainWindow()
        self.canvas = QgsMapCanvas(self.mw)
        self.active = None

    def mainWindow(self):
        return self.mw

    def mapCanvas(self):
        return self.canvas

    def messageBar(self):
        return Bar()

    def activeLayer(self):
        return self.active


class Theme:
    mode = "light"

    def tokens(self):
        return TOKENS[self.mode]

    def on_change(self, fn):
        pass


class Plugin:
    def __init__(self):
        self.iface = Iface()
        self.theme = Theme()


plugin = Plugin()
project = QgsProject.instance()


def gpkg_layer(folder, name, spec, rows):
    mem = QgsVectorLayer("Point?crs=EPSG:32638&" + "&".join(f"field={s}" for s in spec), name, "memory")
    feats = []
    for n, r in enumerate(rows):
        f = QgsFeature(mem.fields())
        f.setAttributes(list(r))
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(500000 + n * 10, 2700000 + n * 7)))
        feats.append(f)
    mem.dataProvider().addFeatures(feats)
    path = os.path.join(folder, name + ".gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName, opts.layerName = "GPKG", name
    err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, project.transformContext(), opts)
    assert err == QgsVectorFileWriter.WriterError.NoError, msg
    lyr = QgsVectorLayer(f"{path}|layername={name}", name, "ogr")
    assert lyr.isValid()
    project.addMapLayer(lyr)
    return lyr


def idx(layer, name):
    return layer.fields().indexOf(name)


def widget(layer, name):
    w = layer.editorWidgetSetup(idx(layer, name))
    return w.type(), w.config()


def window(layer, section):
    w = cw.open_charter(plugin, section, layer)
    w.ask = False
    return w


def rule_row(page, name):
    for r in range(page.rules.rowCount()):
        if page.rules.item(r, 0).data(cw.ROLE) == name:
            return r
    raise KeyError(name)


def field_row(page, name):
    for r in range(page.table.rowCount()):
        if page.table.item(r, 0).text() == name:
            return r
    raise KeyError(name)


# ---- subtypes: defaults, allowed values and required fields are saved from the window ------------------------
work = tempfile.mkdtemp()
pipes = gpkg_layer(work, "pipes", ["kind:string(10)", "dia:integer", "note:string(20)"],
                   [("A", 100, "a"), ("B", 300, "b")])
w = window(pipes, "kinds")
kp = w.pages["kinds"]
kp.field.setCurrentIndex(kp.field.findData("kind"))
kp.field.activated.emit(kp.field.currentIndex())
for code in ("A", "B"):
    kp.add_kind()
    kp.kinds.item(kp.kinds.rowCount() - 1, 0).setText(code)
kp.kinds.setCurrentCell(0, 0)
r = rule_row(kp, "dia")
kp.rules.item(r, 1).setText("100")
kp.rules.item(r, 2).setText("100, 200")
kp.rules.item(r, 3).setCheckState(Qt.CheckState.Checked)
kp.kinds.setCurrentCell(1, 0)
kp.rules.item(rule_row(kp, "dia"), 1).setText("300")
kp.kinds.setCurrentCell(0, 0)
check(kp.rules.item(rule_row(kp, "dia"), 1).text() == "100", "subtypes: going back to a kind shows what was typed")
check(w.apply(), "subtypes: applied")
kinds = {k["code"]: k for k in cm.stored_charter(pipes)["kinds"]}
check(kinds["A"]["defaults"] == {"dia": "100"} and kinds["A"]["lists"] == {"dia": ["100", "200"]}
      and kinds["A"]["required"] == ["dia"] and kinds["B"]["defaults"] == {"dia": "300"},
      f"subtypes: saved ({kinds.get('A', {}).get('defaults')} {kinds.get('A', {}).get('lists')})")
w.pages["kinds"].load()
kp.kinds.setCurrentCell(0, 0)
kp.rules.item(rule_row(kp, "dia"), 1).setText("200")     # an existing kind is edited
w.apply()
kinds = {k["code"]: k for k in cm.stored_charter(pipes)["kinds"]}
check(kinds["A"]["defaults"] == {"dia": "200"}, "subtypes: an edit of an existing kind is saved")
kp.kinds.setCurrentCell(0, 0)
kp.remove_kind()
kp.save()
check([k["code"] for k in w.charter["kinds"]] == ["B"] and w.charter["kinds"][0]["defaults"] == {"dia": "300"},
      "subtypes: removing one kind leaves the next one's rules alone")
w.close()

# ---- renaming a field in the window keeps every rule that names it ------------------------------------------
c = cm.stored_charter(pipes)
c["rules"] = [{"id": "R1", "expr": "\"dia\" > 0 AND note <> 'dia'", "en": "dia", "level": "error", "field": "dia"}]
c["links"] = [{"id": "Klink", "parents": ["kind"], "child": "dia", "pairs": {"A": ["100", "200"]}}]
next(f for f in c["fields"] if f["name"] == "note").update(auto="custom", default="to_string(\"dia\") || dia")
ca.apply_charter(pipes, c, cm.project_lists())
w = window(pipes, "fields")
fp = w.pages["fields"]
fp.table.item(field_row(fp, "dia"), 0).setText("diameter")
w.show_section("kinds")
w.pages["kinds"].kinds.setCurrentCell(0, 0)
check(w.pages["kinds"].rules.item(rule_row(w.pages["kinds"], "diameter"), 1).text() == "200",
      "rename: the subtype page shows the rules under the new name")
check(w.apply(), "rename: applied")
c = cm.stored_charter(pipes)
kinds = {k["code"]: k for k in c["kinds"]}
check(kinds["A"]["defaults"] == {"diameter": "200"} and kinds["A"]["required"] == ["diameter"]
      and kinds["A"]["lists"] == {"diameter": ["100", "200"]}, "rename: subtype rules follow")
check(c["rules"][0]["expr"] == "\"diameter\" > 0 AND note <> 'dia'" and c["rules"][0]["field"] == "diameter",
      f"rename: the rule follows, the text in quotes stays ({c['rules'][0]['expr']})")
check(c["links"][0]["child"] == "diameter", "rename: the linked choice follows")
check(next(f for f in c["fields"] if f["name"] == "note")["default"] == "to_string(\"diameter\") || \"diameter\"",
      "rename: the custom default follows")
check("\"diameter\" > 0" in pipes.constraintExpression(idx(pipes, "diameter")), "rename: the field is still checked")
w.close()
# the same through apply_charter alone (no window)
c = cm.stored_charter(pipes)
next(f for f in c["fields"] if f["name"] == "diameter")["name"] = "size"
ca.apply_charter(pipes, c, cm.project_lists())
c = cm.stored_charter(pipes)
check(c["rules"][0]["field"] == "size" and "\"size\" > 0" in c["rules"][0]["expr"], "rename without the window")

# ---- Field Rules > Apply leaves the fields that were not touched alone ---------------------------------------
NULL = rules.NULL_VALUE
lots = QgsVectorLayer("Point?crs=EPSG:32638&field=use:integer&field=seen:string&field=owner:string"
                      "&field=level:integer", "lots", "memory")
project.addMapLayer(lots)
vmap = [{"<NULL>": NULL}, {"Residential": "1"}, {"Commercial, retail": "2"}]
lots.setEditorWidgetSetup(0, QgsEditorWidgetSetup("ValueMap", {"map": vmap}))
lots.setDefaultValueDefinition(1, QgsDefaultValue("upper('x')", True))
lots.setEditorWidgetSetup(3, QgsEditorWidgetSetup("ValueMap", {"map": [{"Low": "1"}, {"High": "2"}]}))


class Owner:
    def __init__(self):
        self.iface = plugin.iface


def tick(dlg, name):
    next(row for row in dlg.rows if row[0] == name)[1].setChecked(True)


d = rules.RulesDialog(Owner(), lots)
tick(d, "owner")
d._apply()
check(widget(lots, "use")[1].get("map") == vmap, f"Field Rules: the coded list keeps its labels ({widget(lots, 'use')[1]})")
dv = lots.defaultValueDefinition(1)
check(dv.expression() == "upper('x')" and dv.applyOnUpdate(), "Field Rules: 'apply on update' stays")
check(not lots.constraintExpression(0), "Field Rules: no new constraint on a field nobody touched")
check("owner" in [f.name() for i, f in enumerate(lots.fields()) if rules.read_rules(lots)[f.name()].required],
      "Field Rules: the ticked field is required")
d = rules.RulesDialog(Owner(), lots)
tick(d, "use")
d._apply()
check(widget(lots, "use")[1].get("map") == vmap, "Field Rules: ticking Required on the list field keeps its labels")
d = rules.RulesDialog(Owner(), lots)
next(row for row in d.rows if row[0] == "level")[3].setText("1, 2, 3")
d._apply()
check(widget(lots, "level")[1].get("map") == [{"Low": "1"}, {"High": "2"}, {"3": "3"}],
      f"Field Rules: an edited list keeps the labels of the codes it keeps ({widget(lots, 'level')[1].get('map')})")

# ---- the first Apply of a charter keeps labels, defaults and widgets the user made ----------------------------
work = tempfile.mkdtemp()
town = gpkg_layer(work, "town", ["use:integer", "seen:string", "ref:string", "free:string"], [(1, "a", "r", "f")])
town.setEditorWidgetSetup(idx(town, "use"), QgsEditorWidgetSetup("ValueMap", {"map": vmap}))
town.setDefaultValueDefinition(idx(town, "seen"), QgsDefaultValue("upper('x')", True))
related = {"Layer": lots.id(), "Key": "owner", "Value": "owner"}
town.setEditorWidgetSetup(idx(town, "ref"), QgsEditorWidgetSetup("ValueRelation", related))
w = window(town, "fields")
check(w.apply(), "first Apply: applied")
check(widget(town, "use")[1].get("map") == vmap, f"first Apply: labels kept ({widget(town, 'use')[1].get('map')})")
dv = town.defaultValueDefinition(idx(town, "seen"))
check(dv.expression() == "upper('x')" and dv.applyOnUpdate(), "first Apply: 'apply on update' stays")
check(widget(town, "ref")[0] == "ValueRelation" and widget(town, "ref")[1].get("Key") == "owner",
      "first Apply: a related-value widget of the user stays")
check(w.apply() and widget(town, "ref")[0] == "ValueRelation", "second Apply: still there")
fp = w.pages["fields"]
fp.table.cellWidget(field_row(fp, "use"), 10).setCurrentIndex(0)    # the charter's own list is taken off
w.apply()
check(widget(town, "use")[0] != "ValueMap", "a list the charter wrote is removed with its list")
w.close()
# a list written by an older version carries no mark
town.setEditorWidgetSetup(idx(town, "free"), QgsEditorWidgetSetup("ValueMap", {"map": [{"A": "a"}]}))
old = cm.stored_charter(town)
cm.save_project_lists(dict(cm.project_lists(), old=cm.new_list("o", "o", items=[{"code": "a"}], lid="old")))
next(f for f in old["fields"] if f["name"] == "free")["list"] = "old"
cm.write_charter(town, old)
next(f for f in old["fields"] if f["name"] == "free")["list"] = ""
ca.apply_config(town, old, cm.project_lists())
check(widget(town, "free")[0] != "ValueMap", "an older version's list widget is removed with its list")

# ---- the map symbols the user styled ------------------------------------------------------------------------
work = tempfile.mkdtemp()
fac = gpkg_layer(work, "fac", ["kind:string(10)"], [("s",), ("h",)])
c = cm.read_charter(fac)[0]
c["kind_field"] = "kind"
c["kinds"] = [{"code": "s", "en": "School", "color": "#0000ff"}, {"code": "h", "en": "Hospital", "color": "#ff0000"}]
ca.apply_charter(fac, c, {})


def symbol(layer, code):
    for k in layer.renderer().categories():
        if str(k.value()) == code:
            return k.symbol().clone()    # the category (and its symbol) dies with this loop


r = fac.renderer().clone()
for i, cat in enumerate(r.categories()):
    s = cat.symbol().clone()
    s.setSize(7.5)
    r.updateCategorySymbol(i, s)
fac.setRenderer(r)
w = window(fac, "fields")
w.apply()
check(symbol(fac, "s").size() == 7.5, "symbols: an Apply without a change keeps the user's size")
kp = w.pages["kinds"]
w.show_section("kinds")
kp.kinds.item(0, 3).setText("#00ff00")
w.apply()
check(symbol(fac, "s").size() == 7.5 and symbol(fac, "s").color().name() == "#00ff00"
      and symbol(fac, "h").color().name() == "#ff0000", "symbols: a new colour is painted on the user's symbol")
w.show_section("fields")
fp = w.pages["fields"]
fp.table.item(field_row(fp, "kind"), 0).setText("sort")
check(w.apply() and fac.renderer().classAttribute() == "sort" and symbol(fac, "s").size() == 7.5,
      "symbols: a renamed subtype field keeps them")
single = QgsSymbol.defaultSymbol(fac.geometryType())
single.setColor(QColor("#123456"))
from qgis.core import QgsSingleSymbolRenderer  # noqa: E402

fac.setRenderer(QgsSingleSymbolRenderer(single))
w.apply()
check(isinstance(fac.renderer(), QgsSingleSymbolRenderer), "symbols: another style chosen by the user stays")
w.close()

# ---- two projects in one folder -----------------------------------------------------------------------------
folder = tempfile.mkdtemp()


def linked_project(name, parent, child):
    project.clear()
    project.setFileName(os.path.join(folder, name + ".qgz"))
    lyr = gpkg_layer(folder, "data_" + name, ["gov:string(20)", "dist:string(20)"], [(parent, child)])
    c = cm.read_charter(lyr)[0]
    c["links"] = [{"id": "Kgd", "parents": ["gov"], "child": "dist", "pairs": {parent: [child]}}]
    ca.apply_charter(lyr, c, {})
    assert project.write()
    return lyr


def offered():
    look = ca.choices_layer(project, create=False)
    return sorted((f["parent"], f["code"]) for f in look.getFeatures() if f["list"] == "Kgd")


linked_project("north", "N", "n1")
linked_project("south", "S", "s1")
project.clear()
project.read(os.path.join(folder, "north.qgz"))
check(offered() == [("N", "n1")], f"two projects: north still has its choices ({offered()})")
north = project.mapLayersByName("data_north")[0]
check(widget(north, "dist")[1].get("Layer") == ca.choices_layer(project, create=False).id(), "the form finds them")

# a project made by an older version: the plain table, without an owner, shared by both
project.clear()
folder = tempfile.mkdtemp()
linked_project("old1", "N", "n1")
look = ca.choices_layer(project, create=False)
look.dataProvider().deleteFeatures([f.id() for f in look.getFeatures() if f["list"] == ca.OWNER_ROW])
project.write()
check(look.source().endswith("layername=" + ca.CHOICES_TABLE), "older project: the plain table")
linked_project("new2", "S", "s1")
project.clear()
project.read(os.path.join(folder, "old1.qgz"))
check(offered() == [("N", "n1")], f"older project: a new project beside it did not overwrite it ({offered()})")
lyr = project.mapLayersByName("data_old1")[0]
ca.apply_charter(lyr, cm.stored_charter(lyr), {})
check(offered() == [("N", "n1")] and ca.choices_layer(project, create=False).source().endswith(ca.CHOICES_TABLE),
      "older project alone: keeps its table")
# the shared table holds another project's rows: the next Apply moves to a table of its own
other = ca.choices_layer(project, create=False)
f = QgsFeature(other.fields())
f["list"], f["parent"], f["code"] = "Kforeign", "Z", "z"
other.dataProvider().deleteFeatures([x.id() for x in other.getFeatures() if x["list"] == ca.OWNER_ROW])
other.dataProvider().addFeatures([f])
lid = other.id()
ca.apply_charter(lyr, cm.stored_charter(lyr), {})
now = ca.choices_layer(project, create=False)
check(now.id() == lid and not now.source().endswith("layername=" + ca.CHOICES_TABLE) and offered() == [("N", "n1")],
      f"older project: moved to its own table ({now.source().split('|')[-1]})")
project.clear()

# ---- a linked choice with more than 3000 pairs --------------------------------------------------------------
work = tempfile.mkdtemp()
big = gpkg_layer(work, "big", ["gov:string(20)", "dist:string(20)"], [("g1", "d1"), ("g1", "zz"), ("g2", None)])
c = cm.read_charter(big)[0]
c["links"] = [{"id": "Kbig", "parents": ["gov"], "child": "dist",
               "pairs": {f"g{n}": [f"d{m}" for m in range(100)] for n in range(40)}}]
ca.apply_charter(big, c, {})
feats = {f["dist"] if f["dist"] else "": f for f in big.getFeatures()}
check(not QgsVectorLayerUtils.validateAttribute(big, feats["zz"], idx(big, "dist"))[0],
      "4000 pairs: the form refuses a wrong pair")
check(QgsVectorLayerUtils.validateAttribute(big, feats["d1"], idx(big, "dist"))[0], "4000 pairs: accepts a right one")
rep = ch.evaluate(big)
check([(it.id, it.count) for it in rep.items] == [("link:Kbig", 1)], f"4000 pairs: health counts it "
      f"({[(it.id, it.count) for it in rep.items]} {rep.errors[:2]})")
many = [("g1", f"d{n % 120}") for n in range(20000)]
huge = gpkg_layer(tempfile.mkdtemp(), "huge", ["gov:string(20)", "dist:string(20)"], many)
import time  # noqa: E402

t = time.time()
rep = ch.evaluate(huge, c, {})
check(rep.items and rep.items[0].count == sum(1 for n in range(20000) if n % 120 >= 100) and time.time() - t < 20,
      f"4000 pairs, 20,000 rows: {time.time() - t:.1f} s")

# ---- learn from the data: a failed Apply is not reported as done --------------------------------------------
work = tempfile.mkdtemp()
messy = gpkg_layer(work, "messy", ["status:string(5)"], [("ABC"[n % 3],) for n in range(30)])
w = window(messy, "fields")
fp = w.pages["fields"]
fp.add_field()
fp.table.item(fp.table.rowCount() - 1, 0).setText("Status")    # a second column of that name: Apply fails
w.show_section("learn")
lp = w.pages["learn"]
lp.scan()
for r in range(lp.table.rowCount()):
    lp.table.item(r, 0).setCheckState(Qt.CheckState.Checked)
lp.accept()
text = w.status.text()
check("were applied" not in text and "same name" in text and "not applied" in text,
      f"learn: the failure stays on screen ({text})")
w.close()

print("FAILED:" if failures else "all passed", failures if failures else "")
sys.exit(1 if failures else 0)
