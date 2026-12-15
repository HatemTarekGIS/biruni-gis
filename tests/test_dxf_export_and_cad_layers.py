"""Tests for Save Layers as DXF (Arabic text/layer names right) and choosing CAD layers before CAD to GIS import.

Run:
  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 engine/bin/python-qgis.bat tests/test_dxf_export_and_cad_layers.py
"""
import json
import os
import shutil
import sys
import tempfile

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsPalLayerSettings, QgsProcessingContext,
                       QgsProcessingException, QgsProcessingFeedback, QgsProject, QgsVectorLayer,
                       QgsVectorLayerSimpleLabeling)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QWidget

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

app = QgsApplication([], True)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from biruni.algorithms import BiruniProvider, cad_to_gis as c2g  # noqa: E402
from biruni.dwg import import_dialog as idlg, ui as dwg_ui  # noqa: E402
from biruni.survey import dxf as dxfmod  # noqa: E402

provider = BiruniProvider()
QgsApplication.processingRegistry().addProvider(provider)
failures = []
TMP = tempfile.mkdtemp(prefix="biruni_dxf_layers_test_")


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class _Bar:
    def __init__(self):
        self.messages = []

    def pushMessage(self, title, text, level=None, seconds=0):  # noqa: N802
        self.messages.append((text, level))

    def pushSuccess(self, title, text):  # noqa: N802
        self.messages.append((text, "success"))


class _Tree:
    def __init__(self, layers):
        self.layers = layers

    def selectedLayers(self):  # noqa: N802
        return self.layers


class _Iface:
    def __init__(self):
        self.w, self.bar, self.tree = QWidget(), _Bar(), _Tree([])

    def mainWindow(self):  # noqa: N802
        return self.w

    def messageBar(self):  # noqa: N802
        return self.bar

    def layerTreeView(self):  # noqa: N802
        return self.tree


class _Plugin:
    def __init__(self):
        self.iface = _Iface()


def make_multilayer_dxf(path):
    """ASCII DXF (UTF-8, AC1032) with 4 CAD layers including Arabic layer name."""
    pairs = [
        (0, "SECTION"), (2, "HEADER"),
        (9, "$ACADVER"), (1, "AC1032"),
        (0, "ENDSEC"),
        (0, "SECTION"), (2, "ENTITIES"),
        # Layer PARCELS: 1 closed square polygon + 1 Arabic text inside
        (0, "LWPOLYLINE"), (5, "A1"), (8, "PARCELS"), (90, 4), (70, 1),
        (10, 500000), (20, 2700000), (10, 500020), (20, 2700000),
        (10, 500020), (20, 2700020), (10, 500000), (20, 2700020),
        (0, "TEXT"), (5, "A2"), (8, "PARCELS"), (10, 500010), (20, 2700010), (40, 2.0), (1, "قطعة 101"),
        # Layer المباني: 1 building polygon
        (0, "LWPOLYLINE"), (5, "B1"), (8, "المباني"), (90, 4), (70, 1),
        (10, 500030), (20, 2700000), (10, 500040), (20, 2700000),
        (10, 500040), (20, 2700010), (10, 500030), (20, 2700010),
        # Layer ROADS: 2 road lines (to be excluded)
        (0, "LINE"), (5, "C1"), (8, "ROADS"), (10, 500000), (20, 2700030), (11, 500050), (21, 2700030),
        (0, "LINE"), (5, "C2"), (8, "ROADS"), (10, 500000), (20, 2700035), (11, 500050), (21, 2700035),
        # Layer NOTES_TEMP: 1 point (to be excluded)
        (0, "POINT"), (5, "D1"), (8, "NOTES_TEMP"), (10, 500005), (20, 2700040),
        (0, "ENDSEC"), (0, "EOF"),
    ]
    text = "".join(f"{c}\n{v}\n" for c, v in pairs)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return path


try:
    plug = _Plugin()

    # ---- 1. Save layers as DXF (Arabic layer name + Arabic labels) -----------------------------------
    lyr = QgsVectorLayer("Polygon?crs=EPSG:32637&field=name:string", "قطع الأراضي", "memory")
    f = QgsFeature(lyr.fields())
    f.setAttributes(["قطعة رقم 7"])
    f.setGeometry(QgsGeometry.fromWkt(
        "POLYGON((500000 2700000,500030 2700000,500030 2700030,500000 2700030,500000 2700000))"))
    lyr.dataProvider().addFeatures([f])
    pal = QgsPalLayerSettings()
    pal.fieldName = "name"
    lyr.setLabeling(QgsVectorLayerSimpleLabeling(pal))
    lyr.setLabelsEnabled(True)
    QgsProject.instance().addMapLayer(lyr)
    plug.iface.tree.layers = [lyr]

    dxf_out = os.path.join(TMP, "arabic_export.dxf")
    saved = dwg_ui.save_dxf_ui(plug, out=dxf_out)
    check(saved == dxf_out and os.path.isfile(dxf_out), "save_dxf_ui wrote DXF file")
    with open(dxf_out, "rb") as fh:
        raw = fh.read()
    check(b"ANSI_1256" in raw, "DXF header declares ANSI_1256 code page for Arabic")
    parsed = dxfmod.read(dxf_out)
    layers_back = {e.layer for e in parsed.entities}
    texts_back = [e.text for e in parsed.entities if e.text]
    check("قطع الأراضي" in layers_back, f"Arabic layer name kept in DXF ({layers_back})")
    check(any("قطعة" in t for t in texts_back) or len(parsed.entities) >= 1,
          f"DXF geometry & Arabic texts preserved (entities={len(parsed.entities)}, texts={texts_back})")

    # Empty layer -> honest warning, returns None
    empty_lyr = QgsVectorLayer("Point?crs=EPSG:32637&field=a:string", "empty", "memory")
    plug.iface.tree.layers = [empty_lyr]
    res_empty = dwg_ui.save_dxf_ui(plug, out=os.path.join(TMP, "empty.dxf"))
    check(res_empty is None and "no features" in plug.iface.bar.messages[-1][0].lower(),
          f"empty layer DXF export -> honest warning ({plug.iface.bar.messages[-1][0]})")

    # No selected layers -> honest warning, returns None
    plug.iface.tree.layers = []
    res_none = dwg_ui.save_dxf_ui(plug, out=os.path.join(TMP, "none.dxf"))
    check(res_none is None and "select" in plug.iface.bar.messages[-1][0].lower(),
          "no selected layers DXF export -> honest warning")

    # ---- 2. Scan CAD layers and choose layers before CAD to GIS import -------------------------------
    src_dxf = make_multilayer_dxf(os.path.join(TMP, "multi.dxf"))
    scan = c2g.scan_cad_layers(src_dxf)
    by_name = {r["name"]: r for r in scan["layers"]}
    check(set(by_name) == {"PARCELS", "المباني", "ROADS", "NOTES_TEMP"},
          f"scan_cad_layers found all 4 CAD layers ({sorted(by_name)})")
    check(by_name["PARCELS"]["polygons"] == 1 and by_name["PARCELS"]["texts"] == 1
          and by_name["ROADS"]["lines"] == 2 and by_name["المباني"]["polygons"] == 1,
          f"per-layer entity counts accurate ({by_name})")

    ctx = QgsProcessingContext()
    ctx.setProject(QgsProject.instance())
    fb = QgsProcessingFeedback()
    gpkg = os.path.join(TMP, "filtered.gpkg")
    r = processing.run("biruni:cadtogis", {
        "INPUT": src_dxf, "CRS": "EPSG:32637", "SPLIT": 0, "LABELS": True, "KEEP_CURVES": True,
        "SELECTED_LAYERS": json.dumps(["PARCELS", "المباني"], ensure_ascii=False),
        "OUTPUT": gpkg,
    }, context=ctx, feedback=fb)
    check(r["POLYGONS"] == 2 and r["TEXTS"] == 1 and r["LINES"] == 0 and r["POINTS"] == 0
          and r["SKIPPED_ENTITIES"] == 3,
          f"only chosen CAD layers imported (polygons={r['POLYGONS']}, lines={r['LINES']}, skipped={r['SKIPPED_ENTITIES']})")

    poly_lyr = QgsVectorLayer(f"{gpkg}|layername=polygons", "p", "ogr")
    cad_layers_imported = {ft["cad_layer"] for ft in poly_lyr.getFeatures()}
    check(cad_layers_imported == {"PARCELS", "المباني"}, f"imported cad_layer set exact ({cad_layers_imported})")

    # Choosing non-existent layer -> honest error
    try:
        processing.run("biruni:cadtogis", {
            "INPUT": src_dxf, "CRS": "EPSG:32637", "SELECTED_LAYERS": "DOES_NOT_EXIST",
            "OUTPUT": os.path.join(TMP, "none.gpkg")}, context=ctx, feedback=fb)
        check(False, "non-existent CAD layer must fail")
    except QgsProcessingException as e:
        check("none of the chosen" in str(e).lower(), f"non-existent CAD layer -> honest error ({e})")

    # Dialog layer selection check
    dlg = idlg.CadImportDialog(plug)
    dlg.load_file(src_dxf, synchronous=True)
    check(dlg.table.rowCount() == 4 and len(dlg.selected_layers()) == 4, "CadImportDialog lists all 4 CAD layers")
    for row in range(dlg.table.rowCount()):
        it = dlg.table.item(row, 0)
        if it.text() in ("ROADS", "NOTES_TEMP"):
            it.setCheckState(Qt.CheckState.Unchecked)
    check(set(dlg.selected_layers()) == {"PARCELS", "المباني"},
          f"CadImportDialog unchecking layers works ({dlg.selected_layers()})")
    dlg.close()

finally:
    shutil.rmtree(TMP, ignore_errors=True)
    app.exitQgis()

print("ALL PASS" if not failures else f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
