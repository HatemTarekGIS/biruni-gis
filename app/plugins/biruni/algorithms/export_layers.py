import contextlib
import csv
import io
import os
import re

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeatureRequest, QgsField,
                       QgsProcessingException,
                       QgsProcessingParameterBoolean, QgsProcessingParameterCrs, QgsProcessingParameterEnum,
                       QgsProcessingParameterFolderDestination, QgsProcessingParameterMultipleLayers,
                       QgsReferencedRectangle, QgsVectorFileWriter, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType

from .. import safe_write
from ..i18n import tr
from .base import BiruniAlgorithm

# (label, OGR driver, extension, one file for all layers, extra layer options)
FORMATS = [
    ("GeoPackage - all layers in one file", "GPKG", "gpkg", True, []),
    ("Shapefile", "ESRI Shapefile", "shp", False, ["ENCODING=UTF-8"]),
    ("GeoJSON", "GeoJSON", "geojson", False, []),
    ("KML (Google Earth)", "KML", "kml", False, []),
    ("CSV with WKT geometry", "CSV", "csv", False, ["GEOMETRY=AS_WKT"]),
    ("Excel (xlsx)", "XLSX", "xlsx", False, []),
    ("DXF (CAD)", "DXF", "dxf", False, []),
    ("Esri File Geodatabase (.gdb)", "OpenFileGDB", "gdb", True, ["TARGET_ARCGIS_VERSION=ALL"]),
]


def safe_name(text, driver=""):
    if driver == "OpenFileGDB":  # ArcGIS table names: letters, digits, "_"; no leading digit
        s = re.sub(r"\W+", "_", text).strip("_")[:120]
        return s if s and not s[0].isdigit() else f"L_{s}"
    s = re.sub(r'[\\/:*?"<>|]+', "_", text).strip(" .")
    return s or "layer"


class _LayerFailed(Exception):
    pass


def _cut_bytes(text, size):
    """The first whole letters of ``text`` that fit in ``size`` bytes of UTF-8."""
    return text.encode("utf-8")[:size].decode("utf-8", "ignore")


def short_names(names):
    """{long name: name of at most 10 bytes} for a shapefile, whole letters and no two alike."""
    taken = {n.lower() for n in names if len(n.encode("utf-8")) <= 10}
    out = {}
    for name in names:
        if len(name.encode("utf-8")) <= 10:
            continue
        short, k = _cut_bytes(name, 10), 0
        while short.lower() in taken:
            k += 1
            short = _cut_bytes(name, 9 - len(str(k))) + f"_{k}"
        taken.add(short.lower())
        out[name] = short
    return out


class _Rename(QgsVectorFileWriter.FieldValueConverter):
    def __init__(self, names):
        super().__init__()
        self.names = names

    def fieldDefinition(self, field):  # noqa: N802
        out = QgsField(field)
        out.setName(self.names.get(field.name(), field.name()))
        return out

    def convert(self, index, value):
        return value

    def clone(self):
        return _Rename(self.names)


def _too_long(layer, indexes, selected):
    """{field name: values longer than the 254 bytes a shapefile holds}, of the rows being exported."""
    fields = layer.fields()
    text = [i for i in indexes if fields[i].type() == QMetaType.Type.QString]
    counts = {}
    if not text:
        return counts
    request = QgsFeatureRequest().setFlags(Qgis.FeatureRequestFlag.NoGeometry).setSubsetOfAttributes(text)
    for f in (layer.getSelectedFeatures(request) if selected else layer.getFeatures(request)):
        for i in text:
            v = f[i]
            if isinstance(v, str) and len(v) > 63 and len(v.encode("utf-8", "replace")) > 254:
                counts[fields[i].name()] = counts.get(fields[i].name(), 0) + 1
    return counts


def _say_losses(layer, driver, indexes, selected, feedback):
    """What the file of this layer does not hold as the layer does."""
    name = layer.name()
    if layer.subsetString() and not selected:
        feedback.pushWarning(tr("{layer}: the layer has a filter, so only the features it shows were exported."
                                ).format(layer=name))
    if layer.isSpatial() and driver in ("ESRI Shapefile", "GeoJSON", "KML") and QgsWkbTypes.isCurvedType(layer.wkbType()):
        feedback.pushWarning(tr("{layer}: this format holds no curves, so they were written as straight segments. "
                                "GeoPackage keeps them.").format(layer=name))
    if layer.isSpatial() and driver == "XLSX":
        feedback.pushWarning(tr("{layer}: an Excel file holds the table only, not the shapes.").format(layer=name))
    if driver != "ESRI Shapefile":
        return
    for field, n in _too_long(layer, indexes, selected).items():
        feedback.pushWarning(tr("{layer}, field {field}: {n} values are longer than the 254 bytes a shapefile holds "
                                "and were cut. GeoPackage keeps them whole.").format(layer=name, field=field, n=n))
    stamps = [layer.fields()[i].name() for i in indexes if layer.fields()[i].type() == QMetaType.Type.QDateTime]
    if stamps:
        feedback.pushWarning(tr("{layer}: a shapefile has no date and time field, so {fields} was written as text."
                                ).format(layer=name, fields=", ".join(stamps)))


def _name_table(layer, path, renamed, feedback):
    """Beside the shapefile: which short name stands for which field."""
    table = path[:-4] + ".shp.fields.csv"
    if not renamed:
        with contextlib.suppress(OSError):
            os.remove(table)        # ours, from an earlier export: it would be wrong now
        return
    out = io.StringIO(newline="")
    w = csv.writer(out)
    w.writerow(["name in shapefile", "original name"])
    w.writerows([short, long] for long, short in renamed.items())
    safe_write.write_small(table, out.getvalue().encode("utf-8-sig"))
    feedback.pushWarning(tr("{layer}: a shapefile holds only 10 bytes of a field name, so these were shortened: "
                            "{fields}. The list is in {file}.").format(
        layer=layer.name(), fields=", ".join(f"{long} = {short}" for long, short in renamed.items()),
        file=os.path.basename(table)))


@contextlib.contextmanager
def _replacing(path, feedback):
    """The names in the folder are ours and nobody was asked: the old file is replaced only by a whole new one, and
    stays as "(previous)". A file another program holds is left alone and the result gets a number."""
    with safe_write.safe_output(path, keep_previous=True, numbered=True) as out:
        yield out
    if out.previous:
        feedback.pushInfo(tr("The previous copy of {file} was kept as {name}.").format(
            file=os.path.basename(path), name=os.path.basename(out.previous)))
    if out.renamed:
        feedback.pushWarning(tr("{file} is open in another program, so the result was written as {name}.").format(
            file=os.path.basename(path), name=os.path.basename(out.path)))


class ExportLayers(BiruniAlgorithm):
    ID = "exportlayers"
    NAME = "Export layers to a folder"
    GROUP = "Data management"
    GROUP_ID = "data"
    HELP = ("Exports several vector layers at once to a folder, in one format: GeoPackage, Shapefile, "
            "GeoJSON, KML, CSV, Excel, DXF or Esri File Geodatabase. Optionally reprojects them and exports "
            "only the selected features.")

    LAYERS, FORMAT, CRS, SELECTED, FOLDER = "LAYERS", "FORMAT", "CRS", "SELECTED", "FOLDER"

    def flags(self):
        # reads project layers directly (selection) - run on the main thread
        return super().flags() | Qgis.ProcessingAlgorithmFlag.NoThreading

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterMultipleLayers(
            self.LAYERS, tr("Layers"), Qgis.ProcessingSourceType.Vector))
        self.addParameter(QgsProcessingParameterEnum(self.FORMAT, tr("Format"), [tr(f[0]) for f in FORMATS],
                                                     defaultValue=0))
        self.addParameter(QgsProcessingParameterCrs(self.CRS, tr("Reproject to (optional)"), optional=True))
        self.addParameter(QgsProcessingParameterBoolean(self.SELECTED, tr("Selected features only"), False))
        self.addParameter(QgsProcessingParameterFolderDestination(self.FOLDER, tr("Output folder")))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        layers = self.parameterAsLayerList(parameters, self.LAYERS, context)
        label, driver, ext, single, layer_opts = FORMATS[self.parameterAsEnum(parameters, self.FORMAT, context)]
        crs = self.parameterAsCrs(parameters, self.CRS, context)
        selected = self.parameterAsBoolean(parameters, self.SELECTED, context)
        folder = self.parameterAsString(parameters, self.FOLDER, context)
        os.makedirs(folder, exist_ok=True)
        if driver == "KML" and not crs.isValid():
            crs = QgsCoordinateReferenceSystem("EPSG:4326")

        if driver == "DXF":
            # QGIS's own DXF writer: one drawing, one CAD layer per GIS layer, with symbology.
            import processing

            from ..dwg import ui as dwg

            spatial = [lyr for lyr in layers if lyr.isSpatial()]
            left = [lyr.name() for lyr in layers if not lyr.isSpatial()]
            if not spatial:
                raise QgsProcessingException(tr("Nothing was exported."))
            if left:
                feedback.pushWarning(tr("Not in the DXF, because they have no shapes: {layers}.").format(
                    layers=", ".join(left)))
            target = crs if crs.isValid() else spatial[0].crs()
            extent = dwg.layers_extent(spatial, target)
            path = os.path.join(folder, "export.dxf")
            try:
                with _replacing(path, feedback) as out:
                    processing.run("native:dxfexport", {
                        "LAYERS": [lyr.id() for lyr in spatial], "SYMBOLOGY_MODE": 0, "SYMBOLOGY_SCALE": 1000,
                        "CRS": target, "SELECTED_FEATURES_ONLY": selected, "ENCODING": "CP1256",
                        "EXTENT": None if extent is None else QgsReferencedRectangle(extent, target),
                        "USE_LAYER_TITLE": True, "FORCE_2D": False, "MTEXT": True,
                        "EXPORT_LINES_WITH_ZERO_WIDTH": False, "OUTPUT": out.tmp,
                    }, context=context, feedback=feedback, is_child_algorithm=True)
                    if feedback.isCanceled():
                        raise QgsProcessingException(tr("Export was cancelled."))
                    dwg._fix_dxf_codepage(out.tmp, None)     # the engine writes UTF-8 under another header
            except OSError as e:
                raise QgsProcessingException(str(e))
            from ..scrub import after_export
            after_export([out.path], feedback)   # files that leave the office carry no user names or local folders
            return {self.FOLDER: folder, "COUNT": len(spatial)}

        used, plan = set(), []
        single_path = os.path.join(folder, f"export.{ext}")
        for layer in layers:
            base = safe_name(layer.name(), driver)
            name, k = base, 2
            table = driver == "ESRI Shapefile" and not layer.isSpatial()   # a .dbf alone, no .shp
            while name.lower() in used or (table and os.path.exists(os.path.join(folder, f"{name}.shp"))):
                name, k = f"{base}_{k}", k + 1
            used.add(name.lower())
            path = single_path if single else os.path.join(folder, f"{name}.{'dbf' if table else ext}")
            plan.append((layer, name, path))
        try:   # before anything is written: data the open map reads is never replaced under it
            for path in dict.fromkeys(p for _l, _n, p in plan):
                safe_write.refuse_loaded(path)
        except safe_write.OutputInUse as e:
            raise QgsProcessingException(str(e))

        written, failed, renames = [], [], {}

        def write(i, layer, name, path):
            """One layer into ``path`` -> the engine's message when it failed, else ""."""
            opts = QgsVectorFileWriter.SaveVectorOptions()
            opts.driverName = driver
            opts.fileEncoding = "UTF-8"
            opts.layerName = name
            opts.layerOptions = layer_opts
            opts.onlySelectedFeatures = selected
            from .. import scrub
            if scrub.enabled() and scrub.hidden_fields(layer):
                opts.attributes = scrub.visible_indexes(layer)   # fields hidden in the form never leave the office
            if driver == "ESRI Shapefile":
                indexes = opts.attributes or list(range(len(layer.fields())))
                renames[i] = short_names([layer.fields()[j].name() for j in indexes])
                if renames[i]:
                    opts.fieldValueConverter = converter = _Rename(renames[i])  # noqa: F841 - kept while writing
            if crs.isValid() and crs != layer.crs():
                opts.ct = QgsCoordinateTransform(layer.crs(), crs, context.transformContext())
            if single:
                opts.actionOnExistingFile = (QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                                             if os.path.exists(path) and written
                                             else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile)
            err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(layer, path, context.transformContext(), opts)
            feedback.setProgress(100 * (i + 1) / max(len(layers), 1))
            if err != QgsVectorFileWriter.WriterError.NoError:
                return msg or str(err)
            return ""

        def fail(layer, msg):
            failed.append(layer.name())
            feedback.reportError(tr("{layer}: {msg}").format(layer=layer.name(), msg=msg))

        def done(layer, path):
            written.append(path)
            feedback.pushInfo(tr("Exported {layer}").format(layer=layer.name()))
            from .. import scrub
            indexes = scrub.visible_indexes(layer) if scrub.enabled() else list(range(len(layer.fields())))
            _say_losses(layer, driver, indexes, selected, feedback)

        if single:
            try:
                with _replacing(single_path, feedback) as out:
                    for i, (layer, name, _path) in enumerate(plan):
                        if feedback.isCanceled():
                            break
                        msg = write(i, layer, name, out.tmp)
                        if msg:
                            fail(layer, msg)
                        else:
                            done(layer, single_path)
                    if feedback.isCanceled():
                        raise QgsProcessingException(tr("Export was cancelled."))
                    if not written:
                        raise QgsProcessingException(tr("Nothing was exported."))
                    if failed and os.path.exists(single_path):   # a partial file never replaces a good one
                        raise QgsProcessingException(tr(
                            "Some layers could not be exported ({layers}). The existing {file} was not changed. Fix or "
                            "leave out those layers, then export again.").format(
                                layers=", ".join(failed), file=os.path.basename(single_path)))
            except OSError as e:
                raise QgsProcessingException(str(e))
            written = [out.path]
            count = len(plan) - len(failed)
        else:
            for i, (layer, name, path) in enumerate(plan):
                if feedback.isCanceled():
                    break
                extra_cpg = False
                try:
                    with _replacing(path, feedback) as out:
                        msg = write(i, layer, name, out.tmp[:-4] + ".shp" if path.endswith(".dbf") else out.tmp)
                        if msg:
                            raise _LayerFailed(msg)
                        # a table's .cpg is not one of its companions: an old one would block the swap
                        if path.endswith(".dbf") and os.path.exists(path[:-4] + ".cpg"):
                            with contextlib.suppress(FileNotFoundError):
                                os.remove(out.tmp[:-4] + ".cpg")
                                extra_cpg = True
                except (_LayerFailed, OSError) as e:
                    fail(layer, str(e))
                    continue
                if extra_cpg:
                    safe_write.write_small(out.path[:-4] + ".cpg", "UTF-8")
                if driver == "ESRI Shapefile":
                    _name_table(layer, out.path, renames.get(i), feedback)
                done(layer, out.path)
            if not written:
                raise QgsProcessingException(tr("Nothing was exported."))
            count = len(written)
        from ..scrub import after_export
        after_export(sorted(set(written)), feedback)
        return {self.FOLDER: folder, "COUNT": count}
