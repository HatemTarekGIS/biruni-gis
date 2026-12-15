"""Export a recorded GPS track or any point/line layer (with times) to GPX or KML."""
import os

from qgis.core import (Qgis, QgsProcessing, QgsProcessingException, QgsProcessingParameterField,
                       QgsProcessingParameterFileDestination, QgsProcessingParameterNumber,
                       QgsProcessingParameterVectorLayer)

from ..gps.export import extract_layer_tracks, write_gpx, write_kml
from ..i18n import tr
from .base import BiruniAlgorithm


class ExportTrack(BiruniAlgorithm):
    ID = "exporttrack"
    NAME = "Export GPS track (GPX / KML)"
    GROUP = "GPS & field"
    GROUP_ID = "gps"
    HELP = ("Exports a recorded GPS track or any point or line layer (with optional timestamps and elevations) "
            "to GPX 1.1 or KML 2.2 in WGS 84. Points can be grouped into separate tracks by a track field, "
            "and optionally smoothed or simplified before export.")

    INPUT = "INPUT"
    TIME_FIELD = "TIME_FIELD"
    GROUP_FIELD = "GROUP_FIELD"
    NAME_FIELD = "NAME_FIELD"
    ELE_FIELD = "ELE_FIELD"
    SIMPLIFY_M = "SIMPLIFY_M"
    SMOOTH_WINDOW = "SMOOTH_WINDOW"
    OUTPUT = "OUTPUT"

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterVectorLayer(
            self.INPUT, tr("Track or points layer"),
            [QgsProcessing.SourceType.TypeVectorPoint, QgsProcessing.SourceType.TypeVectorLine]))
        self.addParameter(QgsProcessingParameterField(
            self.TIME_FIELD, tr("Time field (empty = find it)"),
            parentLayerParameterName=self.INPUT, optional=True))
        self.addParameter(QgsProcessingParameterField(
            self.GROUP_FIELD, tr("Track grouping field (empty = find it)"),
            parentLayerParameterName=self.INPUT, optional=True))
        self.addParameter(QgsProcessingParameterField(
            self.NAME_FIELD, tr("Track name field (empty = find it)"),
            parentLayerParameterName=self.INPUT, optional=True))
        self.addParameter(QgsProcessingParameterField(
            self.ELE_FIELD, tr("Elevation field (empty = find it)"),
            parentLayerParameterName=self.INPUT, optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.SIMPLIFY_M, tr("Simplify tolerance in metres (0 = off)"),
            Qgis.ProcessingNumberParameterType.Double, 0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.SMOOTH_WINDOW, tr("Smooth window in points (0 = off, e.g. 3 or 5)"),
            Qgis.ProcessingNumberParameterType.Integer, 0, minValue=0, maxValue=21))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.OUTPUT, tr("Output GPX or KML file"),
            fileFilter="GPX (*.gpx);;KML (*.kml)"))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        layer = self.parameterAsVectorLayer(parameters, self.INPUT, context)
        if layer is None or not layer.isValid():
            raise QgsProcessingException(tr("Choose a valid point or line layer."))
        out_path = self.parameterAsFileOutput(parameters, self.OUTPUT, context)
        if not out_path:
            raise QgsProcessingException(tr("Choose an output file path (.gpx or .kml)."))
        time_f = self.parameterAsString(parameters, self.TIME_FIELD, context)
        group_f = self.parameterAsString(parameters, self.GROUP_FIELD, context)
        name_f = self.parameterAsString(parameters, self.NAME_FIELD, context)
        ele_f = self.parameterAsString(parameters, self.ELE_FIELD, context)
        simplify_m = self.parameterAsDouble(parameters, self.SIMPLIFY_M, context)
        smooth_w = self.parameterAsInt(parameters, self.SMOOTH_WINDOW, context)

        if feedback.isCanceled():
            return {}
        try:
            tracks, skipped = extract_layer_tracks(
                layer, time_field=time_f, group_field=group_f, name_field=name_f, ele_field=ele_f,
                transform_context=context.transformContext(), simplify_m=simplify_m, smooth_window=smooth_w,
                prj=context.project(),
            )
        except ValueError as e:
            raise QgsProcessingException(str(e)) from e
        if not tracks:
            raise QgsProcessingException(tr("The layer contains no valid points or lines to export."))
        if feedback.isCanceled():
            return {}
        ext = os.path.splitext(out_path)[1].lower()
        try:
            if ext == ".kml":
                write_kml(tracks, out_path, doc_name=layer.name())
            elif ext == ".gpx":
                write_gpx(tracks, out_path)
            else:
                raise QgsProcessingException(tr("Unsupported output format '{ext}'. Use .gpx or .kml.").format(ext=ext))
        except (ValueError, OSError) as e:
            raise QgsProcessingException(str(e)) from e

        n_pts = sum(len(t["points"]) for t in tracks)
        if skipped:
            feedback.pushWarning(tr("{n} features with empty geometry were skipped.").format(n=skipped))
        feedback.pushInfo(tr("Exported {t} track(s) with {p} point(s) to {path}.").format(
            t=len(tracks), p=n_pts, path=out_path))
        feedback.setProgress(100)
        return {self.OUTPUT: out_path, "TRACK_COUNT": len(tracks), "POINT_COUNT": n_pts, "SKIPPED": skipped}
