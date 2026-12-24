"""Processing algorithm: import survey field-book files (Leica GSI, Trimble JobXML, Topcon GTS-7, Sokkia SDR33,
and CSV/TXT with a column picker) into a 3D point layer with code and description."""
import os

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsFeature, QgsFeatureSink, QgsField, QgsFields,
                       QgsGeometry, QgsPoint, QgsProcessingException, QgsProcessingParameterBoolean,
                       QgsProcessingParameterCrs, QgsProcessingParameterEnum, QgsProcessingParameterFeatureSink,
                       QgsProcessingParameterFile, QgsProcessingParameterString)
from qgis.PyQt.QtCore import QMetaType

from .. import safe_files
from ..i18n import tr
from ..survey import fieldbook as fb
from .base import BiruniAlgorithm

DELIMITERS = [("", "Automatic"), (",", "Comma (,)"), (";", "Semicolon (;)"), ("\t", "Tab"), (" ", "Space")]


class ImportSurveyFieldbook(BiruniAlgorithm):
    """Import survey points with code and description from total-station field books or CSV/TXT."""

    ID = "importfieldbook"
    NAME = "Import survey field book (GSI, JobXML, GTS-7, SDR33, CSV)"
    GROUP = "Survey & CAD"
    GROUP_ID = "survey"
    HELP = ("Imports survey points with point ID, elevation, code and description from Leica GSI (8 and 16), "
            "Trimble JobXML (.jxl), Topcon GTS-7 (.gt7/.gts), Sokkia SDR33 (.sdr), or plain CSV / TXT with a "
            "custom column mapping. Every line or record that could not be understood is counted and reported "
            "in the log so nothing is lost silently.")

    INPUT, FORMAT, CRS = "INPUT", "FORMAT", "CRS"
    CSV_DELIMITER, CSV_HAS_HEADER = "CSV_DELIMITER", "CSV_HAS_HEADER"
    COL_ID, COL_E, COL_N, COL_Z, COL_CODE, COL_DESC = "COL_ID", "COL_E", "COL_N", "COL_Z", "COL_CODE", "COL_DESC"
    OUTPUT = "OUTPUT"

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFile(
            self.INPUT, tr("Survey file"),
            fileFilter=tr("Survey files") + " (*.gsi *.jxl *.gt7 *.gts *.raw *.sdr *.csv *.txt *.asc);;" +
            tr("All files") + " (*.*)"))
        self.addParameter(QgsProcessingParameterEnum(
            self.FORMAT, tr("Format"), [tr(label) for _k, label in fb.FORMATS], defaultValue=0))
        self.addParameter(QgsProcessingParameterCrs(
            self.CRS, tr("Coordinate system of the survey points"), "ProjectCrs"))
        self.addParameter(QgsProcessingParameterEnum(
            self.CSV_DELIMITER, tr("CSV / TXT delimiter"), [tr(label) for _k, label in DELIMITERS], defaultValue=0))
        self.addParameter(QgsProcessingParameterBoolean(
            self.CSV_HAS_HEADER, tr("First row is column names (CSV / TXT)"), defaultValue=True))
        self.addParameter(QgsProcessingParameterString(
            self.COL_ID, tr("Point ID column (name or 1-based number, CSV / TXT)"), defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterString(
            self.COL_E, tr("Easting / X column (name or 1-based number, CSV / TXT)"), defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterString(
            self.COL_N, tr("Northing / Y column (name or 1-based number, CSV / TXT)"), defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterString(
            self.COL_Z, tr("Elevation / Z column (name or 1-based number, CSV / TXT)"), defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterString(
            self.COL_CODE, tr("Code column (name or 1-based number, CSV / TXT)"), defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterString(
            self.COL_DESC, tr("Description column (name or 1-based number, CSV / TXT)"), defaultValue="", optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, tr("Survey points"), Qgis.ProcessingSourceType.VectorPoint))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        path = self.parameterAsFile(parameters, self.INPUT, context)
        if not path or not os.path.isfile(path):
            raise QgsProcessingException(tr("Choose a survey file."))
        fmt = fb.FORMATS[self.parameterAsEnum(parameters, self.FORMAT, context)][0]
        crs = self.parameterAsCrs(parameters, self.CRS, context)
        delim = DELIMITERS[self.parameterAsEnum(parameters, self.CSV_DELIMITER, context)][0]
        has_header = self.parameterAsBool(parameters, self.CSV_HAS_HEADER, context)
        cols = {
            "point_id": self.parameterAsString(parameters, self.COL_ID, context).strip(),
            "easting": self.parameterAsString(parameters, self.COL_E, context).strip(),
            "northing": self.parameterAsString(parameters, self.COL_N, context).strip(),
            "elevation": self.parameterAsString(parameters, self.COL_Z, context).strip(),
            "code": self.parameterAsString(parameters, self.COL_CODE, context).strip(),
            "description": self.parameterAsString(parameters, self.COL_DESC, context).strip(),
        }
        csv_opts = {
            "delimiter": delim or None,
            "has_header": has_header,
            "columns": {k: v for k, v in cols.items() if v},
        }
        try:
            res = fb.parse_file(path, fmt=fmt, csv_options=csv_opts)
        except safe_files.UnsafeFile as e:
            raise QgsProcessingException(tr("The file was refused for safety: {e}").format(e=e))
        except Exception as e:  # noqa: BLE001
            raise QgsProcessingException(tr("Could not read the survey file: {e}").format(e=e))

        if res.is_geographic and (not crs.isValid() or not crs.isGeographic()):
            crs = QgsCoordinateReferenceSystem("EPSG:4326")
            feedback.pushInfo(tr("File contains WGS84 geographic coordinates: output set to EPSG:4326."))
        if crs.isValid() and crs.isGeographic() and fb.not_degrees(res.points):
            raise QgsProcessingException(tr(
                "These coordinates are not degrees, but {crs} is in degrees. Nothing was saved. Choose the "
                "coordinate system (zone) the points were surveyed in.").format(crs=crs.authid()))

        for w in res.warnings:
            feedback.pushWarning(tr(w))
        if res.skipped:
            feedback.pushWarning(tr("{n} line(s) were not understood and skipped:").format(n=res.skipped_count))
            for item in res.skipped[:10]:
                snippet = item.raw.strip()[:80]
                feedback.pushWarning(tr("Line {l}: {r} — {s}").format(l=item.line_no, r=tr(item.reason), s=snippet))
            if res.skipped_count > 10:
                feedback.pushWarning(tr("… and {n} more skipped line(s).").format(n=res.skipped_count - 10))

        if not res.points:
            raise QgsProcessingException(
                tr("No valid survey points were found ({f}; {n} line(s) not understood).").format(
                    f=res.format_name, n=res.skipped_count))

        fields = QgsFields()
        for name, typ in (
            ("point_id", QMetaType.Type.QString),
            ("easting", QMetaType.Type.Double),
            ("northing", QMetaType.Type.Double),
            ("elevation", QMetaType.Type.Double),
            ("code", QMetaType.Type.QString),
            ("description", QMetaType.Type.QString),
            ("source", QMetaType.Type.QString),
            ("line_no", QMetaType.Type.Int),
        ):
            fields.append(QgsField(name, typ))

        flat = sum(1 for p in res.points if p.elevation is None)
        has_z = flat == 0                       # 3D only when every point has a height: none is made up as 0
        if 0 < flat < len(res.points):
            feedback.pushWarning(tr("{n} points have no height: the layer will have no 3D geometry, so that no "
                                    "height of 0 is made up. The heights are in the elevation field.").format(n=flat))
        wkb = Qgis.WkbType.PointZ if has_z else Qgis.WkbType.Point
        sink, sid = self.parameterAsSink(parameters, self.OUTPUT, context, fields, wkb, crs)

        total = len(res.points)
        for i, pt in enumerate(res.points):
            if i % 500 == 0:
                if feedback.isCanceled():
                    return {}
                feedback.setProgress(100.0 * i / max(total, 1))
            feat = QgsFeature(fields)
            geom = (QgsGeometry(QgsPoint(pt.easting, pt.northing, pt.elevation))
                    if has_z else QgsGeometry(QgsPoint(pt.easting, pt.northing)))
            feat.setGeometry(geom)
            feat.setAttributes([pt.point_id, pt.easting, pt.northing, pt.elevation, pt.code, pt.description,
                                pt.source_type, pt.line_no])
            sink.addFeature(feat, QgsFeatureSink.Flag.FastInsert)

        feedback.pushInfo(tr("Imported {n} points ({f}); {s} line(s) skipped.").format(
            n=total, f=res.format_name, s=res.skipped_count))
        feedback.setProgress(100)
        return {
            self.OUTPUT: sid,
            "FORMAT": res.format_name,
            "POINT_COUNT": total,
            "SKIPPED_COUNT": res.skipped_count,
            "SKIPPED_LINES": [(x.line_no, x.reason) for x in res.skipped],
        }
