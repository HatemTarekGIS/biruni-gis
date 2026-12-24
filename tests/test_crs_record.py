r"""What a project remembers (redesign R1): the doctor's choice written for every pair in use with its rule, history
and undo; layers added later; the question about Ain el Abd; the operation recorded at save and the warning when
another one is in use at a later opening.

Run:  engine\bin\python-qgis.bat tests\test_crs_record.py
"""
import math
import os
import sys
import tempfile
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni-crs-")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.environ.get("BIRUNI_PLUGINS") or os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem as CRS, QgsCoordinateTransform,  # noqa: E402
                       QgsCoordinateTransformContext, QgsFeature, QgsGeometry, QgsPointXY, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer)

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
prj = QgsProject.instance()
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_crs_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def section(title, body):
    print("\n== " + title, flush=True)
    try:
        body()
    except Exception as e:  # noqa: BLE001 - count it and go on
        import traceback

        traceback.print_exc()
        check(False, f"{title}: {type(e).__name__}: {e}")


def convert(src, dst, x, y, context=None):
    p = QgsCoordinateTransform(src, dst, context or QgsCoordinateTransformContext()).transform(QgsPointXY(x, y))
    return p.x(), p.y()


def place_in(crs, lon, lat):
    return convert(CRS("EPSG:4326"), crs, lon, lat)


def point_layer(crs, places, name="layer", add=True):
    lyr = QgsVectorLayer("Point?field=n:string", name, "memory")
    lyr.setCrs(crs)
    feats = []
    for lon, lat in places:
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*place_in(crs, lon, lat))))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    lyr.updateExtents()
    if add:
        prj.addMapLayer(lyr)
    return lyr


def saved_layer(crs, places, name="layer"):
    """A point layer in a GeoPackage, so that it comes back with its features when a project is opened."""
    memory = point_layer(crs, places, name, add=False)
    path = os.path.join(TMP, name + "%d.gpkg" % len(os.listdir(TMP)))
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.layerName = name
    QgsVectorFileWriter.writeAsVectorFormatV3(memory, path, QgsCoordinateTransformContext(), options)
    lyr = QgsVectorLayer(path, name, "ogr")
    if not lyr.crs().authid():
        lyr.setCrs(crs)
    prj.addMapLayer(lyr)
    return lyr


def finish():
    print("\n%d failure(s)" % len(failures))
    for f in failures:
        print("  -", f)
    sys.stdout.flush()
    os._exit(1 if failures else 0)


RIYADH, JEDDAH, DAMMAM, JAZAN = (46.6753, 24.7136), (39.19, 21.49), (50.10, 26.43), (42.55, 16.89)
TABUK, NEOM, KUWAIT = (36.57, 28.38), (34.80, 28.10), (47.98, 29.37)

import json  # noqa: E402

from qgis.gui import QgsMessageBar  # noqa: E402
from qgis.PyQt.QtCore import QCoreApplication  # noqa: E402
from qgis.PyQt.QtWidgets import QPushButton  # noqa: E402

from biruni import crs_doctor  # noqa: E402
from biruni.crs import operations as ops, record  # noqa: E402

bar = QgsMessageBar()
iface = types.SimpleNamespace(messageBar=lambda: bar)
plugin = types.SimpleNamespace(iface=iface)
undo_install = record.install(plugin)
watch = undo_install.watch


def turn():
    for _i in range(5):
        QCoreApplication.processEvents()


def press(label):
    for item in list(watch.bars):
        for button in item.findChildren(QPushButton):
            if button.text() == label:
                button.click()
                turn()
                return True
    return False


def fresh(*systems, map_crs="EPSG:32638"):
    prj.clear()
    turn()
    watch.drop_bars()
    bar.clearWidgets()
    prj.setCrs(CRS(map_crs))
    turn()
    out = [saved_layer(CRS(s), [RIYADH], "l" + s.split(":")[1]) for s in systems]
    turn()
    return out


def reopen(name):
    path = os.path.join(TMP, name + ".qgs")
    assert prj.write(path)
    check(not prj.isDirty(), f"{name}: the project is clean after saving")
    prj.clear()
    turn()
    bar.clearWidgets()
    assert prj.read(path)
    turn()
    return path


AIN = ("EPSG:20438", "EPSG:20437", "EPSG:4204")
TARGETS = ("EPSG:32638", "EPSG:4326", "EPSG:3857")


def states(extra=()):
    context = prj.transformContext()
    return {(a, b): context.calculateCoordinateOperation(CRS(a), CRS(b)) for a in AIN + ("EPSG:20439",) + tuple(extra)
            for b in TARGETS}


def chain_for(a, b, key="EPSG:9362+9383"):
    return next(o for o in ops.candidates(CRS(a), CRS(b), [RIYADH]) if o.key == key).proj


def doctor():
    layers = fresh(*AIN, "EPSG:4326")
    # something the user chose by hand, for another datum: it must survive everything below
    context = prj.transformContext()
    cairo = ops.candidates(CRS("EPSG:4229"), CRS("EPSG:4326"), [(31.2, 30.0)])[0].proj
    context.addCoordinateOperation(CRS("EPSG:4229"), CRS("EPSG:4326"), cairo)
    prj.setTransformContext(context)
    before = states()
    check(len(watch.bars) == 1, "the question is on screen before the choice")
    found = crs_doctor.datum_findings(layers[0], prj, RIYADH)
    fixes = found[0].fixes
    check(len(found) == 1 and len(fixes) == 1 and "about 3 m (2 m + 1 m" in fixes[0]["label"]
          and "±18 m" in found[0].detail and "11.4 m" in found[0].detail and "moves 3 layer(s)" in found[0].detail,
          f"the doctor offers the route and says what would move: {found[0].detail}")
    text = crs_doctor.apply_fix(fixes[0], prj, iface)
    after = states()
    wanted = [(a, b) for a in AIN for b in TARGETS]
    check(all(after[p] == chain_for(*p) for p in wanted),
          "every Ain el Abd system in use is pinned against the map's system, WGS 84 and Web Mercator "
          f"({sum(bool(after[p]) for p in wanted)}/{len(wanted)})")
    check("3 layer(s)" in text and "11.4 m" in text, f"the answer says what moved: {text}")
    rules, history = record.rules(prj), record.history(prj)
    check(len(rules) == 1 and rules[0]["key"] == "EPSG:9362+9383" and history[0]["what"] == "pin"
          and abs(history[0]["metres"] - 11.4) < 0.1 and history[0]["who"] and history[0]["when"],
          f"the rule and a line of history are kept: {history[:1]}")
    check(ops.in_use(CRS("EPSG:20438"), prj.crs(), prj, [RIYADH]).source == "rule", "in use: a rule of Biruni")
    reverse = ops.in_use(prj.crs(), CRS("EPSG:20438"), prj, [RIYADH])
    check(reverse.source == "rule" and reverse.operation.key == "EPSG:9383+9362" and not reverse.fallback,
          f"the other direction is the same route backwards ({reverse.operation.key})")

    # a layer of the same datum added later follows the rule
    saved_layer(CRS("EPSG:20439"), [DAMMAM], "later")
    turn()
    check(states()[("EPSG:20439", "EPSG:32638")] == chain_for("EPSG:20439", "EPSG:32638"),
          "a layer added after the choice follows it")
    check(not watch.bars, "no question once a rule is in force")

    # the Undo button of the message bar
    buttons = [b for item in bar.items() for b in item.findChildren(QPushButton) if b.text() == "Undo"]
    check(len(buttons) == 1, "the bar offers Undo")
    buttons[0].click()
    check(states() == before and not record.rules(prj) and record.history(prj)[0]["what"] == "undo"
          and prj.transformContext().calculateCoordinateOperation(CRS("EPSG:4229"), CRS("EPSG:4326")) == cairo,
          "Undo puts every pair back exactly, the later layer's too, and leaves the other choice alone")

    # after reopening, the doctor still offers the way back
    crs_doctor.apply_fix(crs_doctor.datum_findings(layers[0], prj, RIYADH)[0].fixes[0], prj)
    reopen("pinned")
    lyr = next(l for l in prj.mapLayers().values() if l.crs().authid() == "EPSG:20438")
    check(states()[("EPSG:20438", "EPSG:32638")] == chain_for("EPSG:20438", "EPSG:32638") and not watch.bars,
          "the choice is in the saved project; nothing is asked")
    back = [f for f in crs_doctor.datum_findings(lyr, prj, RIYADH)[0].fixes if f["action"] == "undo_transform"]
    check(len(back) == 1, "the doctor offers to go back")
    crs_doctor.apply_fix(back[0], prj)
    check(all(not states()[(a, b)] for a in AIN for b in TARGETS) and not record.rules(prj),
          "going back after reopening empties the pairs again")


def other_stored():
    layers = fresh("EPSG:20438")
    wrong = next(o for o in ops.candidates(CRS("EPSG:20438"), CRS("EPSG:32638"), [RIYADH]) if o.key == "EPSG:1056")
    context = prj.transformContext()
    context.addCoordinateOperation(CRS("EPSG:20438"), prj.crs(), wrong.proj)
    prj.setTransformContext(context)
    found = crs_doctor.datum_findings(layers[0], prj, RIYADH)
    check(found and found[0].severity == "warning" and "Kuwait" in found[0].detail
          and "about 3 m" in found[0].fixes[0]["label"] and "±18 m" in found[0].fixes[1]["label"],
          "a Kuwait choice in Riyadh: warned, the route offered and the direct set too")
    # a stored choice whose grid is not here
    layers = fresh("EPSG:20438", map_crs="EPSG:9358")
    grid = next(o for o in ops.candidates(CRS("EPSG:20438"), prj.crs(), [RIYADH]) if o.key == "EPSG:9363")
    context = prj.transformContext()
    context.addCoordinateOperation(CRS("EPSG:20438"), prj.crs(), grid.proj)
    prj.setTransformContext(context)
    use = ops.in_use(CRS("EPSG:20438"), prj.crs(), prj, [RIYADH])
    found = crs_doctor.datum_findings(layers[0], prj, RIYADH)
    check(use.fallback and use.source == "project" and found and found[0].severity == "warning"
          and "ARAMCO_AAA-KSAGRF_6.tac" in found[0].detail, f"a missing grid is named: {found and found[0].detail}")


def question():
    check("biruni.crs_ui.truth" not in sys.modules, "the panel is not imported before a button is pressed")
    opened = []
    fresh()
    lyr = saved_layer(CRS("EPSG:20438"), [RIYADH], "old plan")
    prj.setDirty(False)
    turn()
    text = watch.bars[0].text() if watch.bars else ""
    check(len(watch.bars) == 1 and "old plan" in text and "18 m" in text and "3 m" in text and "11.4 m" in text
          and not prj.isDirty() and not record.read(prj, "crs/decided", []),
          f"one bar, nothing written: {text}")
    saved_layer(CRS("EPSG:20437"), [RIYADH], "another")
    turn()
    check(len(watch.bars) == 1, "asked once")
    import biruni.crs_ui.truth as truth

    truth.open = lambda plugin, layer=None, **kw: opened.append(layer.name())
    check(press("Compare and choose") and opened == ["old plan"], f"compare opens the panel for the layer {opened}")

    fresh("EPSG:20438")
    before = states()
    check(press("Keep the current one") and states() == before and not watch.bars
          and record.history(prj)[0]["what"] == "keep current", "keeping writes the decision only")
    reopen("kept")
    check(not watch.bars, "a project with a decision is not asked again")

    fresh("EPSG:20438")
    check(len(watch.bars) == 1, "the question again in a new project")
    prj.setCrs(CRS("EPSG:20438"))
    turn()
    check(not watch.bars and not watch.meeting, "the map took the layer's system: the question goes away")
    prj.setCrs(CRS("EPSG:32638"))
    turn()
    check(len(watch.bars) == 1, "and comes back when the two meet again")
    prj.removeAllMapLayers()
    turn()
    check(not watch.bars, "the layer was removed: the question goes away")

    fresh("EPSG:20438", map_crs="EPSG:20437")
    check(not watch.bars, "no question when the map is on the same datum")
    fresh()
    saved_layer(CRS("EPSG:20438"), [KUWAIT], "kuwait")
    turn()
    check(not watch.bars, "Kuwait City: the engine's 1 m set is better, no question")


def drift():
    fresh("EPSG:20438")
    watch.drop_bars()
    record.write(prj, "crs/decided", ["ainelabd"])
    path = os.path.join(TMP, "drift.qgs")
    assert prj.write(path)
    used = record.read(prj, "crs/used", {})
    rec = used.get("EPSG:20438 | EPSG:32638", {})
    check(rec.get("key") == "EPSG:1111" and rec.get("proj") and not prj.isDirty(), f"recorded at save: {rec}")
    check(prj.transformContext().calculateCoordinateOperation(CRS("EPSG:20438"), prj.crs()) == "",
          "recording stores no operation")

    # as if the engine that saved it had used the route: the record holds the route's answer
    chain = chain_for("EPSG:20438", "EPSG:32638")
    x, y = rec["in"]
    rec.update(proj=chain, name="the route", out=list(ops._run(chain, CRS("EPSG:20438"), prj.crs(), x, y)[:2]))
    prj.writeProject.disconnect(watch.on_write)
    record.write(prj, "crs/used", used)

    def old_file(name):
        prj.writeProject.disconnect(watch.on_write) if connected[0] else None
        connected[0] = False
        record.write(prj, "crs/used", used)
        target = os.path.join(TMP, name)
        assert prj.write(target)
        prj.writeProject.connect(watch.on_write)
        connected[0] = True
        return target

    connected = [False]
    older = old_file("older.qgs")

    def open_older():
        prj.clear()
        turn()
        bar.clearWidgets()
        assert prj.read(older)
        turn()

    open_older()
    text = watch.bars[0].text() if watch.bars else ""
    check(len(watch.bars) == 1 and "the route" in text and "11.4 m" in text and not prj.isDirty(),
          f"a later opening with another operation says so: {text}")
    reopen("unanswered")
    check(len(watch.bars) == 1, "not answered: the record is kept at save and the next opening asks again")
    check(press("Keep the previous one")
          and prj.transformContext().calculateCoordinateOperation(CRS("EPSG:20438"), prj.crs()) == chain
          and not watch.bars and record.history(prj)[0]["what"] == "keep previous",
          "keep the previous one: it is stored, at the user's click")
    reopen("kept_previous")
    check(not watch.bars, "and not asked again")

    open_older()
    check(press("Accept the new one") and record.read(prj, "crs/used", {})["EPSG:20438 | EPSG:32638"]["key"]
          == "EPSG:1111" and prj.transformContext().calculateCoordinateOperation(CRS("EPSG:20438"), prj.crs()) == "",
          "accept the new one: only the record changes")
    reopen("accepted")
    check(not watch.bars, "and not asked again")


def removal():
    undo_install()
    fresh("EPSG:20438")
    check(not watch.bars, "after unloading nothing is watched")


section("the doctor's choice", doctor)
section("choices made before", other_stored)
section("the question about Ain el Abd", question)
section("another operation at a later opening", drift)
section("unload", removal)
finish()
