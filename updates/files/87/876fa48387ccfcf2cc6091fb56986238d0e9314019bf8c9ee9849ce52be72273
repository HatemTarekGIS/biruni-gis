import contextlib
import os
import re

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProcessingException,
                       QgsProcessingParameterBoolean, QgsProcessingParameterCrs, QgsProcessingParameterEnum,
                       QgsProcessingParameterFolderDestination, QgsProcessingParameterMultipleLayers,
                       QgsVectorFileWriter)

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

            path = os.path.join(folder, "export.dxf")
            try:
                with _replacing(path, feedback) as out:
                    processing.run("native:dxfexport", {
                        "LAYERS": [lyr.id() for lyr in layers], "SYMBOLOGY_MODE": 0, "SYMBOLOGY_SCALE": 1000,
                        "CRS": crs if crs.isValid() else layers[0].crs(), "SELECTED_FEATURES_ONLY": selected,
                        "USE_LAYER_TITLE": True, "FORCE_2D": False, "MTEXT": True,
                        "EXPORT_LINES_WITH_ZERO_WIDTH": False, "OUTPUT": out.tmp,
                    }, context=context, feedback=feedback, is_child_algorithm=True)
                    if feedback.isCanceled():
                        raise QgsProcessingException(tr("Export was cancelled."))
            except OSError as e:
                raise QgsProcessingException(str(e))
            from ..scrub import after_export
            after_export([out.path], feedback)   # files that leave the office carry no user names or local folders
            return {self.FOLDER: folder, "COUNT": len(layers)}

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

        written, failed = [], []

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
                done(layer, out.path)
            if not written:
                raise QgsProcessingException(tr("Nothing was exported."))
            count = len(written)
        from ..scrub import after_export
        after_export(sorted(set(written)), feedback)
        return {self.FOLDER: folder, "COUNT": count}
