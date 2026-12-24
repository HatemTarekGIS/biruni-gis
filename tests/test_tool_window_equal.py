r"""No result may differ from the engine's window. For every tool of the toolbox, of Egypt and Saudi Arabia and of the
ribbon: the engine's plain window and Biruni's dressed one are filled with the same values and must give the same
parameters and the same Python command; then both are run to fresh outputs, by their own Run, and the outputs compared
(vector: fields, count and every geometry and attribute; raster: size, system, position and band checksums).

The work is split over several processes. A tool that cannot be compared here is listed below with its reason; the test
fails for a tool that is neither compared nor listed, and for a listed one that can be compared after all.

Run:  engine\bin\python-qgis.bat tests\test_tool_window_equal.py
"""
import faulthandler
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import tool_window_testlib as lib

SHARDS = 8

# The same words for the same reason, so that the list stays readable
WEB = "asks a server on the internet"
FILE = "needs a file of a special format that a fixture cannot stand for"
NOT_COMPARED = {}
for _why, _ids in (
        (WEB, ("biruni:cadastrelookup", "biruni:downloadboundaries", "biruni:downloaddem", "biruni:downloadlandcover",
               "biruni:downloadosm", "biruni:downloadoverture", "biruni:downloadsentinel2", "biruni:peopleinpolygons")),
        (FILE, ("biruni:analysetrack", "biruni:cadtogis", "biruni:checkseal", "biruni:deliverycheck",
                "biruni:fieldtofinish", "biruni:floorplantoindoor", "biruni:georefpdf", "biruni:importfieldbook",
                "biruni:indoorroute", "biruni:landxmlimport", "biruni:opennationalformat", "biruni:photostopoints",
                "biruni:runarcpyscript", "biruni:scantoparcels", "biruni:whatsapplocations", "native:importphotos")),
        ("needs photos attached to the features", ("biruni:exportphotos",)),
        ("needs a print layout in the project", ("biruni:liveqr", "native:atlaslayouttopdf", "native:printlayouttoimage",
                                                 "native:printlayouttopdf")),
        ("needs control points picked by hand", ("biruni:localization", "biruni:similaritytransform")),
        ("needs a place clicked on the map", ("biruni:wrongplace",)),
        ("needs a list of layers with their export settings, filled by its own widget", ("native:dxfexport",)),
        ("needs accuracy or satellite columns, as a GNSS receiver writes them", ("biruni:gnssquality",))):
    NOT_COMPARED.update(dict.fromkeys(_ids, _why))
# Values that differ by themselves between two runs: compared by the number of rows and the columns only
RANDOM = {"native:randomextract", "native:randompointsinextent", "native:randompointsinpolygons",
          "native:randompointsonlines", "qgis:randompointsinsidepolygons", "native:randomselection",
          "qgis:randompointsalongline", "native:kmeansclustering",
          "biruni:sealfiles"}     # its sharing links are encrypted with a fresh random number every time


def catalogue_ids():
    """-> the ids of the toolbox, of the two countries' tools and of the ribbon's commands, sorted"""
    from biruni import commands, toolbox_catalog
    from biruni import regions

    ids = {e for _k, _t, _i, entries in toolbox_catalog.CATEGORIES for e in entries if not e.startswith("cmd:")}
    for cc in ("EG", "SA"):
        ids.update(regions.tool_ids(cc))
    ids.update(c.alg for c in commands.CATALOG.values() if c.alg)
    return sorted(ids)


# ---- one process ------------------------------------------------------------------------------------------------
def fixtures():
    from osgeo import gdal, osr
    from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer

    layers = {kind: lib.make_file(kind, n) for kind, n in (("point", 60), ("line", 30), ("polygon", 40))}
    layers["polygon2"] = lib.make_file("polygon", 25, name="others")
    table = os.path.join(lib.folder(), "table.csv")
    with open(table, "w", encoding="utf-8") as f:
        f.write("id,name,value,x,y\n" + "".join(f"{i},Item {i},{i * 3},{300000 + i},{3300000 + i}\n" for i in range(1, 21)))
    layers["table"] = QgsVectorLayer(table, "table", "ogr")
    QgsProject.instance().addMapLayer(layers["table"])
    box = layers["polygon"].extent()
    for name, shift in (("dem", 0), ("dem2", 40)):
        path = os.path.join(lib.folder(), name + ".tif")
        cell = max(box.width(), box.height()) / 100
        data = gdal.GetDriverByName("GTiff").Create(path, 100, 100, 1, gdal.GDT_Float32)
        data.SetGeoTransform((box.xMinimum(), cell, 0, box.yMinimum() + cell * 100, 0, -cell))
        srs = osr.SpatialReference()
        srs.ImportFromEPSG(32636)
        data.SetProjection(srs.ExportToWkt())
        import numpy

        yy, xx = numpy.mgrid[0:100, 0:100]
        data.GetRasterBand(1).WriteArray((numpy.hypot(xx - 50, yy - 40) * 3 + shift).astype("float32"))
        data = None
        layers[name] = QgsRasterLayer(path, name)
        QgsProject.instance().addMapLayer(layers[name])
    lib.set_active(layers["polygon"])
    return layers


def _vector_for(types, layers):
    from qgis.core import Qgis

    kinds = [Qgis.ProcessingSourceType(int(t)) for t in types]
    if Qgis.ProcessingSourceType.VectorPolygon in kinds:
        return layers["polygon"]
    if Qgis.ProcessingSourceType.VectorLine in kinds:
        return layers["line"]
    if Qgis.ProcessingSourceType.VectorPoint in kinds:
        return layers["point"]
    if Qgis.ProcessingSourceType.Vector in kinds:
        return layers["table"]
    return layers["polygon"]


def values_for(alg, layers):
    """A value for every input the tool cannot do without, by the kind of the parameter."""
    from qgis.core import QgsProcessingParameterDefinition as D

    values, used = {}, []
    for p in alg.parameterDefinitions():
        if p.isDestination() or p.flags() & D.Flag.FlagHidden:
            continue
        kind, optional = p.type(), bool(p.flags() & D.Flag.FlagOptional)
        default = p.defaultValue()
        if kind in ("source", "vector", "maplayer", "layer") and not optional:
            layer = _vector_for(getattr(p, "dataTypes", lambda: [])(), layers)
            if layer is layers["polygon"] and layer.id() in used:
                layer = layers["polygon2"]
            used.append(layer.id())
            values[p.name()] = layer.id()
        elif kind == "raster" and not optional:
            values[p.name()] = layers["dem2" if layers["dem"].id() in used else "dem"].id()
            used.append(layers["dem"].id())
        elif kind == "multilayer" and not optional:
            if int(p.layerType()) == 3:     # rasters
                values[p.name()] = [layers["dem"].id(), layers["dem2"].id()]
            else:
                values[p.name()] = [layers["polygon"].id(), layers["polygon2"].id()]
        elif kind == "field" and not optional and default in (None, ""):
            parent = values.get(p.parentLayerParameterName())
            parent = next((x for x in layers.values() if x.id() == parent), layers["polygon"])
            numeric = p.dataType() == p.DataType.Numeric
            text = p.dataType() == p.DataType.String
            names = [f.name() for f in parent.fields() if (not numeric or f.isNumeric()) and (not text or not f.isNumeric())
                     and f.name() != "fid"]
            if names:
                values[p.name()] = [names[0]] if p.allowMultiple() else names[0]
        elif kind == "distance" and default in (None, 0, ""):
            values[p.name()] = 25
        elif kind == "number" and default in (None, "") and not optional:
            values[p.name()] = 2
        elif kind == "crs" and default in (None, "") and not optional:
            values[p.name()] = "EPSG:32636"
        elif kind == "extent" and default in (None, "") and not optional:
            e = layers["polygon"].extent()
            values[p.name()] = f"{e.xMinimum()},{e.xMaximum()},{e.yMinimum()},{e.yMaximum()} [EPSG:32636]"
        elif kind == "point" and default in (None, "") and not optional:
            c = layers["polygon"].extent().center()
            values[p.name()] = f"{c.x()},{c.y()} [EPSG:32636]"
        elif kind == "expression" and default in (None, "") and not optional:
            values[p.name()] = "1 = 1"
        elif kind == "string" and default in (None, "") and not optional:
            values[p.name()] = "a"
    return values


# A tool that needs more than the kind of a parameter says: {parameter: value, or a function of the fixtures}
def _on_line(layers, last=False):
    geometry = next(layers["line"].getFeatures()).geometry()
    points = list(geometry.vertices())
    point = points[-1 if last else 0]
    return f"{point.x()},{point.y()} [EPSG:32636]"


def _category(index):
    def value(layers):
        field = layers["point"].fields().indexOf("use")
        return str(sorted(layers["point"].uniqueValues(field), key=str)[index])
    return value


def _interpolation(layers):
    return f"{layers['point'].source()}::~::0::~::{layers['point'].fields().indexOf('id')}::~::0"


def _date_field(layers):
    return next((f.name() for f in layers["point"].fields() if f.isDateOrTime()), "built")


_REGRESSION = {"DEPENDENT": "area", "EXPLANATORY": ["id"]}
SPECIAL = {
    "gdal:rasterize": {"FIELD": "id", "UNITS": 1, "WIDTH": 10, "HEIGHT": 10},
    "native:minimumboundinggeometry": {"TYPE": 0},
    "native:heatmapkerneldensityestimation": {"PIXEL_SIZE": 10},
    "native:reclassifybytable": {"TABLE": [0, 100, 1, 100, 1000, 2]},
    "native:serviceareafrompoint": {"START_POINT": _on_line},
    "native:shortestpathpointtolayer": {"START_POINT": _on_line},
    "native:shortestpathpointtopoint": {"START_POINT": _on_line, "END_POINT": lambda x: _on_line(x, True)},
    "biruni:ssols": _REGRESSION, "biruni:ssgwr": _REGRESSION,
    "biruni:sshotspots": {"FIELD": "area"}, "biruni:ssincremental": {"FIELD": "area"}, "biruni:ssscale": {"FIELD": "area"},
    "biruni:sscolocation": {"INPUT": "point", "CATEGORY": "use", "CATEGORY_A": _category(0), "CATEGORY_B": _category(1)},
    "biruni:ssemerging": {"INPUT": "point", "TIME": _date_field},
    "biruni:comparelayers": {"KEY": "id"},
    "biruni:convertheights": {"FIELD": "id"},
    "biruni:landxmlexport": {"PARCELS": "polygon"},
    "biruni:lasvolume": {"POLYGONS": "polygon"},
    "biruni:guesscrs": {"INPUT": "point"},
    "qgis:idwinterpolation": {"INTERPOLATION_DATA": _interpolation, "PIXEL_SIZE": 20},
    "qgis:tininterpolation": {"INTERPOLATION_DATA": _interpolation, "PIXEL_SIZE": 20},
}


def outputs_for(alg, into):
    """A file in a folder of this run for every output the tool makes."""
    from qgis.core import QgsProcessingParameterDefinition as D

    out = {}
    for p in alg.destinationParameterDefinitions():
        if p.flags() & D.Flag.FlagHidden:
            continue
        optional = bool(p.flags() & D.Flag.FlagOptional)
        if optional and not p.createByDefault():
            continue
        if p.type() == "folderDestination":
            out[p.name()] = os.path.join(into, p.name())
            os.makedirs(out[p.name()], exist_ok=True)
            continue
        ext = p.defaultFileExtension() or "dat"
        if p.type() in ("sink", "vectorDestination"):
            offered = getattr(p, "supportedOutputVectorLayerExtensions", lambda: ["gpkg"])()
            ext = "gpkg" if "gpkg" in offered else ext
        out[p.name()] = os.path.join(into, f"{p.name()}.{ext}")
    return out


def digest_vector(path):
    from qgis.core import QgsVectorLayer

    probe = QgsVectorLayer(path, "probe", "ogr")
    if not probe.isValid():
        return None
    parts = [s.split("!!::!!")[1] for s in probe.dataProvider().subLayers()] or [""]
    out = []
    for part in parts:
        layer = QgsVectorLayer(f"{path}|layername={part}" if part else path, "probe", "ogr")
        keep = [i for i, f in enumerate(layer.fields()) if f.name() != "fid"]
        rows = sorted((bytes(f.geometry().asWkb()).hex() if f.hasGeometry() else "",
                       "|".join(str(f[i]) for i in keep)) for f in layer.getFeatures())
        out.append((part, [(layer.fields()[i].name(), layer.fields()[i].typeName()) for i in keep], layer.featureCount(),
                    hashlib.sha1(repr(rows).encode("utf-8", "replace")).hexdigest()))
    return out


def digest(path, loose):
    """What a file holds, not its bytes (a GeoPackage carries the time it was written)."""
    from osgeo import gdal

    if not os.path.exists(path):
        return "missing"
    if os.path.isdir(path):
        return {name: digest(os.path.join(path, name), loose) for name in sorted(os.listdir(path))}
    ext = os.path.splitext(path)[1].lower()
    if ext in (".tif", ".tiff", ".sdat", ".vrt", ".asc", ".img"):
        data = gdal.Open(path)
        if data is not None:
            bands = [data.GetRasterBand(i + 1).Checksum() for i in range(data.RasterCount)]
            return (data.RasterXSize, data.RasterYSize, data.GetProjection(),
                    [round(v, 6) for v in data.GetGeoTransform()], None if loose else bands)
    if ext in (".gpkg", ".shp", ".geojson", ".kml", ".gml", ".tab", ".fgb", ".sqlite", ".dxf", ".csv"):
        found = digest_vector(path)
        if found is not None:
            return [(n, f, c) for n, f, c, _h in found] if loose else found
    return "exists"         # pages, spreadsheets, packages: they carry times of their own


def same_results(results, into):
    """The results of a run, without what names the folder of this run."""
    out = {}
    for key, value in sorted((results or {}).items()):
        if key == "CHILD_INPUTS":
            continue
        text = re.sub(r"\\+", "/", str(value)).replace(into.replace("\\", "/"), "<out>")
        text = re.sub(r"_[0-9a-f]{8}(_[0-9a-f]{4}){3}_[0-9a-f]{12}", "_<id>", text)     # ids of layers
        out[key] = "<layer>" if "memory" in text or "object at 0x" in text else text
    return out


def shard(index, count, report):
    plugin, _check, _done = lib.boot("en")
    from biruni import tool_window
    from biruni.ui_kit import testing
    from qgis.core import QgsApplication, QgsProject, QgsProcessingParameterDefinition
    from qgis.PyQt.QtWidgets import QDialog, QMessageBox

    said = []
    QMessageBox.warning = staticmethod(lambda _p, _t, text, *a: said.append(text))
    QMessageBox.question = staticmethod(lambda *a: QMessageBox.StandardButton.Yes)
    QDialog.exec = lambda self: 0
    QMessageBox.exec = lambda self: int(QMessageBox.StandardButton.Yes.value)     # the engine's field mapping asks
    layers = fixtures()
    base = set(QgsProject.instance().mapLayers())
    registry = QgsApplication.processingRegistry()
    rows = {}

    def clean():
        QgsProject.instance().removeMapLayers([i for i in QgsProject.instance().mapLayers() if i not in base])

    def typed(widget):
        """(asMap, asPythonCommand) of what the form holds, or the refusal."""
        alg = widget.algorithm()
        try:
            parameters = widget.mainWidget().createProcessingParameters()
        except Exception as e:  # noqa: BLE001 - both windows must refuse the same way
            return "refused", type(e).__name__
        context = widget.processingContext()
        return (json.dumps(alg.asMap(parameters, context), sort_keys=True, default=str),
                alg.asPythonCommand(parameters, context))

    def run(widget, into):
        finished = []
        widget.algorithmFinished.connect(lambda ok, results: finished.append((ok, results)))
        said.clear()
        dressing = tool_window.dressing(widget)
        if dressing is not None:
            dressing._allow = True      # a warning or a soft stop of the check is not a difference of results
        widget.runAlgorithm()
        end = time.time() + 120
        while not finished and widget.isRunning() and time.time() < end:
            testing.pump(10)
        testing.pump(5)
        bar = widget.messageBar().currentItem() if widget.messageBar() is not None else None
        if os.environ.get("EQUAL_ONLY") and not finished:
            print("LOG", widget.algorithm().id(), said, bar.text() if bar else None, widget.findChild(__import__("qgis.PyQt.QtWidgets", fromlist=["x"]).QTextBrowser, "txtLog").toPlainText()[:1800], flush=True)
        if not finished:
            why = said[-1] if said else (bar.text() if bar else None) or widget.findChild(__import__("qgis.PyQt.QtWidgets", fromlist=["x"]).QTextBrowser,
                                                        "txtLog").toPlainText()[-300:]
            return False, {}, why
        ok, results = finished[0]
        if os.environ.get("EQUAL_ONLY"):
            print("LOG", widget.algorithm().id(), widget.findChild(__import__("qgis.PyQt.QtWidgets", fromlist=["x"]).QTextBrowser, "txtLog").toPlainText()[:1800], flush=True)
        why = "" if ok else widget.findChild(__import__("qgis.PyQt.QtWidgets", fromlist=["x"]).QTextBrowser,
                                             "txtLog").toPlainText()[-300:]
        return ok, results, why

    only = os.environ.get("EQUAL_ONLY")                 # "id id": just these, to look into one
    for alg_id in (only.split() if only else catalogue_ids())[index::count]:
        row = rows[alg_id] = {"params": None, "run": None, "why": ""}
        faulthandler.dump_traceback_later(150, exit=True)      # a tool that waits for an answer shows where
        alg = registry.algorithmById(alg_id)
        if alg is None:
            row["why"] = "not on this computer"
            continue
        try:
            values = values_for(alg, layers)
            for name, value in SPECIAL.get(alg_id, {}).items():
                if callable(value):
                    value = value(layers)
                values[name] = layers[value].id() if isinstance(value, str) and value in layers else value
            # the engine asks a question of its own (no test can answer it) when a field mapping gets an input that is not
            # the active layer: so the tool's first input is made the active one, as it is when a user opens the tool
            by_id = {x.id(): x for x in layers.values()}
            lib.set_active(next((by_id[v] for v in values.values() if isinstance(v, str) and v in by_id),
                                layers["polygon"]))
            shared = tempfile.mkdtemp(prefix="eq_", dir=lib.folder())
            params = dict(values, **outputs_for(alg, shared))
            plain = tool_window.engine_window(alg_id, params)
            ours = tool_window.open(alg_id, params)
            if plain is None or ours is None:
                row["why"] = "no window"
                continue
            own_window = type(ours).__name__ not in ("AlgorithmWidget", "GdalAlgorithmWidget")
            row["dressed"] = tool_window.dressing(ours) is not None
            if own_window:
                row["why"] = "a window of the tool's own: it stays the engine's"
                continue
            if not row["dressed"] or tool_window.dressing(plain) is not None:
                row["why"] = "DIFFERENT: the wrong kind of window"
                continue
            ran = tool_window.dressing(ours)
            ran.check_now()
            row["params"] = typed(plain) == typed(ours)
            if not row["params"]:
                row["why"] = f"DIFFERENT: {typed(plain)} != {typed(ours)}"
                continue
            if alg_id in NOT_COMPARED:
                continue
            script = {"gdal:fillnodata": "gdal_fillnodata", "gdal:merge": "gdal_merge",
                      "gdal:polygonize": "gdal_polygonize"}.get(alg_id)
            if script and not os.path.exists(os.path.join(sys.base_prefix, "Scripts", script + ".py")):
                row["why"] = f"cannot run on this computer: the engine folder has no {script}.py"
                continue
            watershed = registry.algorithmById("grass:r.watershed")
            if alg_id == "biruni:streamsbasins" and not (watershed and watershed.canExecute()[0]):
                row["why"] = "cannot run on this computer: it calls GRASS, which is not set up here"
                continue
            ok_can, reason = alg.canExecute()
            if not ok_can:
                row["why"] = "cannot run on this computer: " + reason[:120]
                continue
            outcomes = []
            for widget in (plain, ours):
                # now and then an output cannot be opened right after the run (biruni:ssrates does it with the engine's
                # window alone, without any code of this window): such a run is made again
                for _attempt in range(5):
                    into = tempfile.mkdtemp(prefix="run_", dir=lib.folder())
                    widget.setParameters(dict(values, **outputs_for(alg, into)))
                    ok, results, why = run(widget, into)
                    if "not correctly generated" not in why:
                        break
                    clean()
                loose = alg_id in RANDOM
                files = {k: digest(v, loose) for k, v in outputs_for(alg, into).items()}
                outcomes.append((ok, None if loose else same_results(results, into), files, why))
                clean()
                widget.show()
            a, b = outcomes
            if a[:3] != b[:3]:
                row["why"] = f"DIFFERENT: {a} != {b}"[:2000]
                row["run"] = False
            elif not a[0]:
                row["why"] = "fails in both windows: " + a[3].replace("\n", " ")[-220:]
            else:
                row["run"] = True
        except Exception as e:  # noqa: BLE001
            import traceback

            row["why"] = "DIFFERENT: the test itself: " + traceback.format_exc()[-600:]
            del e
        finally:
            for widget in (locals().get("plain"), locals().get("ours")):
                try:
                    widget.close()
                except (AttributeError, RuntimeError):
                    pass
            plain = ours = None
            clean()
            testing.pump(1)
            with open(report, "w", encoding="utf-8") as f:
                json.dump(rows, f, ensure_ascii=False)
    lib.finish(0)


# ---- the whole ---------------------------------------------------------------------------------------------------
def main():
    started = time.time()
    into = lib.folder("equal_")
    reports = [os.path.join(into, f"shard{i}.json") for i in range(SHARDS)]
    logs = [open(os.path.join(into, f"shard{i}.log"), "w", encoding="utf-8") for i in range(SHARDS)]
    processes = [subprocess.Popen([sys.executable, os.path.abspath(__file__), "--shard", str(i), str(SHARDS), reports[i]],
                                  stdout=logs[i], stderr=subprocess.STDOUT) for i in range(SHARDS)]
    failures = []
    for i, process in enumerate(processes):
        try:
            code = process.wait(timeout=540)
        except subprocess.TimeoutExpired:
            process.kill()
            code = "timeout"
        if code != 0:
            failures.append(f"process {i} ended with {code}: see {into}\\shard{i}.log")
    rows = {}
    for path in reports:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                rows.update(json.load(f))
    params = [a for a, r in rows.items() if r["params"]]
    ran = [a for a, r in rows.items() if r["run"]]
    for alg_id, row in sorted(rows.items()):
        if row["why"].startswith("DIFFERENT"):
            failures.append(f"{alg_id}: {row['why']}")
    listed = {a: NOT_COMPARED.get(a) or r["why"] for a, r in rows.items() if not r["run"]}
    unexplained = sorted(a for a, r in rows.items() if not r["run"] and a not in NOT_COMPARED
                         and not r["why"].startswith(("a window of", "cannot run", "not on this", "DIFFERENT")))
    print(f"{len(rows)} tools; same parameters and command: {len(params)}; same results of a run: {len(ran)};"
          f" not compared by a run: {len(listed)}")
    for alg_id in sorted(listed):
        print(f"  not run: {alg_id}: {str(listed[alg_id])[:260]}")
    for alg_id in unexplained:
        failures.append(f"{alg_id}: neither compared nor listed")
    for alg_id in NOT_COMPARED:
        if rows.get(alg_id, {}).get("run"):
            failures.append(f"{alg_id}: listed as not comparable, but it was compared")
    for failure in failures:
        print("FAIL " + failure[:1200])
    print(f"{time.time() - started:.0f} s; " + ("ALL PASS" if not failures else f"{len(failures)} FAILED"))
    sys.stdout.flush()
    os._exit(1 if failures else 0)


if __name__ == "__main__":
    if "--shard" in sys.argv:
        at = sys.argv.index("--shard")
        shard(int(sys.argv[at + 1]), int(sys.argv[at + 2]), sys.argv[at + 3])
    else:
        main()
