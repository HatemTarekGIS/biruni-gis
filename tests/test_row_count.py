r"""The engine's count of a large filtered GeoPackage table is a guess: every place of Biruni that shows it, writes
it into a report or decides with it must give the true number, or none.

Run:  engine\bin\python-qgis.bat tests\test_row_count.py
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
from biruni.ui_kit import testing  # noqa: E402

app = testing.boot("en")
from osgeo import ogr  # noqa: E402
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsProcessingFeedback,  # noqa: E402
                       QgsProject, QgsVectorLayer)

sys.path.insert(0, os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
import processing  # noqa: E402

check, done = testing.checker()
tmp = tempfile.mkdtemp(prefix="rows_")


def part(name, work):
    """One place; an error there is a failure of that place and the others still run."""
    try:
        work()
    except Exception as e:  # noqa: BLE001 - reported
        check(False, f"{name}: {type(e).__name__}: {e}")


ROWS, KEPT = 150000, 7


def make(name, rows=ROWS):
    path = os.path.join(tmp, name + ".gpkg")
    store = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    from osgeo import osr

    srs = osr.SpatialReference()
    srs.ImportFromEPSG(32637)
    made = store.CreateLayer("t", srs, ogr.wkbPoint)
    made.CreateField(ogr.FieldDefn("n", ogr.OFTInteger))
    store.ExecuteSQL(f"WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<{rows}) "
                     "INSERT INTO t(n) SELECT x FROM c")
    made = store = None
    # points, written with the driver so that the file's own triggers keep its count
    store = ogr.Open(path, 1)
    table = store.GetLayer(0)
    store.StartTransaction()
    for k in range(1, 21):
        feature = table.GetFeature(k)
        feature.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({500000 + k * 100} {2400000 + k * 50})"))
        table.SetFeature(feature)
    store.CommitTransaction()
    table = store = None
    return path


path = make("big")


def layer(subset=f"n <= {KEPT}", add=False, source=None):
    made = QgsVectorLayer((source or path) + "|layername=t", "big", "ogr")
    made.setSubsetString(subset)
    if add:
        QgsProject.instance().addMapLayer(made)
    return made


lyr = layer()
check(lyr.featureCount() == ROWS, f"the fault itself: the engine answers {lyr.featureCount()} for {KEPT}")


# ---- the module ------------------------------------------------------------------------------------------------
def module():
    from biruni import row_count as rc

    check(not rc.certain(lyr) and rc.shown(lyr) is None, "a large filtered table: not certain, nothing shown")
    check(rc.exact(lyr) == KEPT and rc.count(lyr) == KEPT, "counted by reading")
    check(rc.more_than(lyr, KEPT - 1) and not rc.more_than(lyr, KEPT), "more_than")
    check(not rc.is_empty(lyr) and rc.is_empty(layer("n < 0")), "is_empty")
    check(rc.shown(layer("")) == ROWS, "without a filter the number is the engine's")
    check(rc.shown(layer("SELECT * FROM t WHERE n <= 7")) == KEPT, "a whole SELECT is counted by the engine")
    small = make("small", 99999)
    check(rc.shown(layer(source=small)) == KEPT, "a table under the engine's line is certain")
    edited = layer()
    edited.startEditing()
    feature = QgsFeature(edited.fields())
    feature["n"] = 3
    edited.addFeature(feature)
    check(rc.shown(edited) is None and rc.exact(edited) == KEPT + 1, "unsaved edits are counted too")
    edited.rollBack()
    deleted = layer("")
    deleted.startEditing()
    deleted.deleteFeatures(list(range(10, 70000)))
    check(rc.shown(deleted) == ROWS - 69990 == rc.exact(deleted), "unsaved deletions without a filter")
    deleted.rollBack()
    memory = QgsVectorLayer("Point?field=n:integer", "m", "memory")
    batch = []
    for i in range(100100):
        f = QgsFeature(memory.fields())
        f.setAttributes([i])
        batch.append(f)
    memory.dataProvider().addFeatures(batch)
    memory.setSubsetString('"n" < 7')
    check(rc.shown(memory) == KEPT, f"a temporary layer counts right ({memory.featureCount()})")
    feedback = QgsProcessingFeedback()
    feedback.cancel()
    check(rc.exact(layer(""), feedback) is None, "a cancelled count gives no number")


part("module", module)


# ---- shown to the user -----------------------------------------------------------------------------------------
def facts():
    from biruni.layer_info import layer_facts
    from biruni.vault import catalog

    check(layer_facts(lyr)["count"] is None, f"layer information shows no number ({layer_facts(lyr)['count']})")
    entry = catalog.layer_entry(lyr)
    check(entry.facts.get("count") is None, f"the vault shows no number ({entry.facts.get('count')})")


def plate():
    from biruni.layers_panel.menu import plate as p

    got = p.summary([lyr], None, 0)
    check(f"{ROWS:,}" not in " ".join(got.parts), f"the layer's menu head ({got.parts})")


def style():
    from biruni.style_ui.dock import StyleDock

    text = StyleDock._subtitle(None, lyr, "point")
    check(f"{ROWS:,}" not in text, f"the style pane's heading ({text!r})")


def snapshot():
    from biruni.dashboard import profiler
    from biruni.select_ui import engine
    from biruni.ui_kit import sources

    got = profiler.profile_layer({"snap": sources.snapshot(lyr)})
    check(got["total"] == KEPT, f"the dashboard's total ({got['total']})")
    got = engine.select_work({"snap": sources.snapshot(lyr), "expression": '"n" > 0'}, QgsProcessingFeedback())
    check(got["n"] == KEPT and got["total"] == KEPT, f"select: {got['n']} of {got['total']}")


def select_dock():
    from biruni import select_ui

    plugin = testing.FakePlugin("light")
    plugin.mw.resize(1100, 900)
    plugin.mw.show()
    mine = layer(add=True)
    plugin.iface.mapCanvas().setLayers([mine])
    dock = select_ui.open(plugin, "data", mine.id())
    for _ in range(100):
        testing.pump(100)
        if dock._last == (KEPT, KEPT):
            break
    check(dock._last == (KEPT, KEPT) and "150" not in dock.count.label.text(),
          f"select: the true number, counted in a task ({dock._last}, {dock.count.label.text()!r})")
    select_ui.close(plugin)
    QgsProject.instance().removeAllMapLayers()


def astrolabe():
    from biruni.astrolabe.layers import LayerSource as Layers

    project = QgsProject.instance()
    mine = layer(add=True)
    reach = Layers.__new__(Layers)
    reach.cap, reach.project, reach._cache, reach.capped = 1000, project, {}, {}
    reach.layer = lambda _key: mine
    reach.items = lambda _key: [1] * KEPT
    check(Layers.count(reach, "x") == KEPT, f"the astrolabe's count ({Layers.count(reach, 'x')})")
    project.removeAllMapLayers()


# ---- reports ---------------------------------------------------------------------------------------------------
def charter():
    from biruni.charter import dictionary

    for health in (False, True):
        html = dictionary.build_html([lyr], health=health)
        check(f">{ROWS}<" not in html and f": {ROWS}<" not in html, f"data dictionary (health={health}): no guess")
        if health:
            check(f": {KEPT}<" in html and f">{KEPT}<" in html, "data dictionary: the true number")


def passport():
    from biruni.fingerprint import passport as pp

    got = pp.results(lyr, [{"id": "r", "kind": "not_null", "params": {"field": "n"}}], QgsProject.instance())
    check(got[0]["of"] == KEPT, f"the certificate's quality passport ({got[0]['of']} features)")


def export_gdb():
    from biruni.export_gdb import export_layers_to_gdb

    report = export_layers_to_gdb([lyr], os.path.join(tmp, "out.gdb"))
    got = [e["features"] for e in report.exported]
    check(got == [KEPT], f"the file geodatabase report ({got})")


def delivery():
    import openpyxl

    from biruni.algorithms import BiruniProvider

    provider = BiruniProvider()
    QgsApplication.processingRegistry().addProvider(provider)
    mine = layer(add=True)
    spec = os.path.join(tmp, "spec.xlsx")
    make_id = next(a.id() for a in provider.algorithms() if "spec" in a.name() and "deliver" in a.name())
    processing.run(make_id, {"LAYERS": [mine], "OUTPUT": spec})
    book = openpyxl.load_workbook(spec)
    sheet = book.worksheets[0]
    head = [c.value for c in sheet[1]]
    row = next(r for r in sheet.iter_rows(min_row=2) if r[0].value == "big")
    row[3].value = 100                       # at least 100 features
    book.save(spec)
    check_id = next(a.id() for a in provider.algorithms() if "deliver" in a.name() and a.id() != make_id)
    report = os.path.join(tmp, "delivery.xlsx")
    out = processing.run(check_id, {"SPEC": spec, "LAYERS": [mine], "OUTPUT": "memory:", "REPORT": report})
    values = [str(f["value"]) for f in out["OUTPUT"].getFeatures() if "few" in str(f.attributes()).lower()]
    check(values == [str(KEPT)], f"delivery check: too few features is reported with the true number ({values}, {head})")
    cells = [c for ws in openpyxl.load_workbook(report).worksheets for r in ws.iter_rows(values_only=True) for c in r]
    check(ROWS not in cells and KEPT in cells, "delivery report: the true number")
    QgsProject.instance().removeAllMapLayers()


# ---- decisions -------------------------------------------------------------------------------------------------
def convert():
    from biruni.crs_ui import convert as c

    _layer, count, _fallback = c.write(lyr, QgsCoordinateReferenceSystem("EPSG:4326"), os.path.join(tmp, "conv.gpkg"))
    check(count == KEPT, f"conversion of a filtered layer succeeds with {count}")


def arcs():
    from biruni.shparc import io

    io.save_gpkg(lyr, os.path.join(tmp, "arcs.gpkg"), "arcs")
    check(True, "a filtered layer saved as GeoPackage is not called unreadable")


def watermark():
    from biruni.watermark import core

    n, _curved = core._write(lyr, os.path.join(tmp, "mark.gpkg"), b"k" * 32, 0.01, None)
    check(n == KEPT, f"a marked copy of a filtered layer is made ({n})")


def key_field():
    from biruni import cartography

    got = cartography._key_field(layer(f"n <= {KEPT}"))
    check(got is not None and got.name() in ("fid", "n"), f"manual labels find the key ({got and got.name()})")


def limits():
    from biruni.pubmap import build
    from biruni.quality import health

    old = build.MAX_FEATURES
    build.MAX_FEATURES = 100
    try:
        build.collect([lyr], {}, QgsProject.instance(), lambda *a: None)
        check(True, "publish: a filtered layer under the limit is not refused")
    finally:
        build.MAX_FEATURES = old
    old = health.MAX_FEATURES
    health.MAX_FEATURES = 1000
    try:
        kinds = [i.kind for i in health.scan_layer(lyr, QgsProject.instance())]
        check("sampled" not in kinds, f"health: all 7 were read, not a sample ({kinds})")
        kinds = [i.kind for i in health.scan_layer(layer("n <= 2000"), QgsProject.instance())]
        check("sampled" in kinds, "health: 2000 over a limit of 1000 is a sample")
    finally:
        health.MAX_FEATURES = old


def thematic():
    from biruni.map_studio import thematic as t
    from biruni.spatial_stats import advisor

    check(not t.is_big(lyr) and t.is_big(layer("")), "a filtered layer of 7 is not called big")
    said = " | ".join(m for _level, m in advisor.inspect(lyr))
    check(str(ROWS) not in said and str(KEPT) in said, f"spatial statistics advice ({said[:200]})")


for name, work in (("layer facts", facts), ("menu head", plate), ("style pane", style), ("snapshot", snapshot), ("select pane", select_dock),
                   ("astrolabe", astrolabe), ("data dictionary", charter), ("passport", passport),
                   ("file geodatabase", export_gdb), ("delivery check", delivery), ("conversion", convert),
                   ("arcs", arcs), ("watermark", watermark), ("key field", key_field), ("limits", limits),
                   ("thematic", thematic)):
    part(name, work)


def cost():
    from biruni import row_count as rc

    million = layer("n <= 500000", source=make("million", 1000000))
    start = time.perf_counter()
    n = rc.exact(million)
    seconds = time.perf_counter() - start
    check(n == 500000 and seconds < 20, f"500,000 of a million counted in {seconds:.2f} s")
    start = time.perf_counter()
    rc.certain(million)
    check(time.perf_counter() - start < 0.05, "asking whether a number is certain reads nothing")


part("cost", cost)
done()
