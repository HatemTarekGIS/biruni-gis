import datetime as dt
import os

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFeatureSink,
                       QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProcessingException,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFile, QgsVectorLayer)
from qgis.PyQt.QtCore import QDate, QDateTime, QMetaType, QTime, Qt

from ..gps.analysis import analyse
from ..i18n import tr
from .base import BiruniAlgorithm

TIME_FIELDS = ("time", "timestamp", "datetime", "date_time", "begin", "when")
# the field a GPX "track_points" / "route_points" layer groups its points by (one value per track or route)
GROUP_FIELDS = ("track_fid", "route_fid")


def _to_datetime(v):
    """A time as a naive datetime in UTC (what the tool writes), or None."""
    if isinstance(v, QDateTime):
        return v.toUTC().toPyDateTime().replace(tzinfo=None) if v.isValid() else None
    if isinstance(v, dt.datetime):
        return v.astimezone(dt.timezone.utc).replace(tzinfo=None) if v.tzinfo else v
    if isinstance(v, str) and v:
        try:
            t = dt.datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
        return t.astimezone(dt.timezone.utc).replace(tzinfo=None) if t.tzinfo else t
    return None


def _qdt(t):
    """A naive UTC datetime as a QDateTime in UTC (a date-time field the Temporal Controller can use)."""
    if t is None:
        return None
    return QDateTime(QDate(t.year, t.month, t.day), QTime(t.hour, t.minute, t.second), Qt.TimeSpec.UTC)


def split_tracks(points):
    """Points [(group, time, lat, lon)] -> [(group, [(time, lat, lon, None)])], groups in the order of the file."""
    order, groups = [], {}
    for g, t, la, lo in points:
        if g not in groups:
            groups[g] = []
            order.append(g)
        groups[g].append((t, la, lo, None))
    return [(g, groups[g]) for g in order]


class AnalyseTrack(BiruniAlgorithm):
    ID = "analysetrack"
    NAME = "Import and analyse a GPS track"
    GROUP = "GPS & field"
    GROUP_ID = "gps"
    HELP = ("Reads a track recorded with a phone or GPS receiver (GPX, or KML/GeoJSON points with a time) and "
            "produces the track line with its statistics - distance, duration, moving time, average and "
            "maximum speed - the points with their speed, and the places where the device stopped for a "
            "minute or more.")

    INPUT, POINTS, TRACK, STOPS = "INPUT", "POINTS", "TRACK", "STOPS"

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFile(
            self.INPUT, tr("Track file"), fileFilter="GPX (*.gpx);;KML (*.kml *.kmz);;GeoJSON (*.geojson *.json);;"
                                                     "All files (*.*)"))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.TRACK, tr("Track"), Qgis.ProcessingSourceType.VectorLine))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.POINTS, tr("Track points"), Qgis.ProcessingSourceType.VectorPoint))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.STOPS, tr("Stops"), Qgis.ProcessingSourceType.VectorPoint))

    def _open(self, path):
        if path.lower().endswith(".gpx"):
            lyr = QgsVectorLayer(f"{path}|layername=track_points", "pts", "ogr")
            if lyr.isValid() and lyr.featureCount() > 0:
                return lyr
            lyr = QgsVectorLayer(f"{path}|layername=route_points", "pts", "ogr")
            if lyr.isValid() and lyr.featureCount() > 0:
                return lyr
        lyr = QgsVectorLayer(path, "pts", "ogr")
        return lyr if lyr.isValid() else None

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        path = self.parameterAsFile(parameters, self.INPUT, context)
        src = self._open(path)
        if src is None:
            raise QgsProcessingException(tr("Could not read {p}").format(p=path))
        to_wgs = QgsCoordinateTransform(src.crs(), QgsCoordinateReferenceSystem("EPSG:4326"),
                                        context.transformContext())
        names = [f.name() for f in src.fields()]
        tfield = next((n for n in names if n.lower() in TIME_FIELDS), None)
        gfield = next((n for n in names if n in GROUP_FIELDS), None)
        raw = []
        for f in src.getFeatures():
            g = f.geometry()
            if g.isNull() or g.isEmpty():
                continue
            group = f[gfield] if gfield else None
            for v in g.vertices():  # points, or the vertices of a line without times
                p = to_wgs.transform(QgsPointXY(v.x(), v.y()))
                t = _to_datetime(f[tfield]) if tfield else None
                raw.append((group, t, p.y(), p.x()))
        if not raw:
            raise QgsProcessingException(tr("The file contains no track points."))
        tracks = split_tracks(raw)
        names_by_group = self._track_names(path, gfield)
        stem = os.path.splitext(os.path.basename(path))[0]

        crs = QgsCoordinateReferenceSystem("EPSG:4326")
        pf = QgsFields()
        for n, t in (("time", QMetaType.Type.QDateTime), ("lat", QMetaType.Type.Double),
                     ("lon", QMetaType.Type.Double), ("speed_kmh", QMetaType.Type.Double),
                     ("track", QMetaType.Type.Int)):
            pf.append(QgsField(n, t))
        psink, pid = self.parameterAsSink(parameters, self.POINTS, context, pf, Qgis.WkbType.Point, crs)
        tf = QgsFields()
        for n, t in (("name", QMetaType.Type.QString), ("start", QMetaType.Type.QDateTime),
                     ("end", QMetaType.Type.QDateTime), ("duration_min", QMetaType.Type.Double),
                     ("moving_min", QMetaType.Type.Double), ("distance_km", QMetaType.Type.Double),
                     ("avg_kmh", QMetaType.Type.Double), ("moving_avg_kmh", QMetaType.Type.Double),
                     ("max_kmh", QMetaType.Type.Double), ("points", QMetaType.Type.Int),
                     ("stops", QMetaType.Type.Int), ("track", QMetaType.Type.Int)):
            tf.append(QgsField(n, t))
        tsink, tid = self.parameterAsSink(parameters, self.TRACK, context, tf, Qgis.WkbType.LineString, crs)
        sf = QgsFields()
        for n, t in (("start", QMetaType.Type.QDateTime), ("end", QMetaType.Type.QDateTime),
                     ("minutes", QMetaType.Type.Double), ("track", QMetaType.Type.Int)):
            sf.append(QgsField(n, t))
        ssink, sid = self.parameterAsSink(parameters, self.STOPS, context, sf, Qgis.WkbType.Point, crs)

        total_m, total_stops, made, untimed = 0.0, 0, 0, False
        for group, pts in tracks:
            if feedback.isCanceled():
                break
            if len(pts) < 2:
                feedback.pushWarning(tr("A track with a single point was left out."))
                continue
            made += 1
            timed = all(p[0] is not None for p in pts)
            if timed:
                pts.sort(key=lambda p: p[0])
            else:
                untimed = True
                base = dt.datetime(2000, 1, 1)
                pts = [(base, la, lo, v) for _, la, lo, v in pts]
            st = analyse(pts)
            for (t, la, lo, _), v in zip(pts, st.speeds):
                o = QgsFeature(pf)
                o.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(lo, la)))
                o.setAttributes([_qdt(t) if timed else None, la, lo, v if timed else None, made])
                psink.addFeature(o, QgsFeatureSink.Flag.FastInsert)
            if len(tracks) == 1:
                name = stem
            else:
                name = names_by_group.get(group) or f"{stem} - {made}"
            o = QgsFeature(tf)
            o.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(p[2], p[1]) for p in pts]))
            o.setAttributes([name, _qdt(st.start) if timed else None, _qdt(st.end) if timed else None,
                             round(st.duration_s / 60, 1) if timed else None,
                             round(st.moving_s / 60, 1) if timed else None,
                             round(st.distance_m / 1000, 3), st.avg_kmh if timed else None,
                             st.moving_avg_kmh if timed else None, st.max_kmh if timed else None, st.points,
                             len(st.stops) if timed else None, made])
            tsink.addFeature(o, QgsFeatureSink.Flag.FastInsert)
            for s_ in (st.stops if timed else []):
                o = QgsFeature(sf)
                o.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(s_.lon, s_.lat)))
                o.setAttributes([_qdt(s_.start), _qdt(s_.end), s_.minutes, made])
                ssink.addFeature(o, QgsFeatureSink.Flag.FastInsert)
            total_m += st.distance_m
            total_stops += len(st.stops) if timed else 0
        if untimed:
            feedback.pushWarning(tr("The points have no time: only the distance can be measured."))
        if not made:
            raise QgsProcessingException(tr("The file contains no track with two points or more."))
        if made > 1:
            feedback.pushInfo(tr("{n} tracks found in the file: each one is a line of its own.").format(n=made))

        feedback.pushInfo(tr("{n} points, {km} km, {stops} stops.").format(
            n=sum(len(p) for _g, p in tracks), km=round(total_m / 1000, 3), stops=total_stops))
        return {self.TRACK: tid, self.POINTS: pid, self.STOPS: sid, "DISTANCE_KM": round(total_m / 1000, 3),
                "STOP_COUNT": total_stops, "TRACK_COUNT": made}

    @staticmethod
    def _track_names(path, gfield):
        """{track number in the file: its name} of a GPX file (empty for the other formats)."""
        if not gfield or not path.lower().endswith(".gpx"):
            return {}
        layer = QgsVectorLayer(f"{path}|layername={'tracks' if gfield == 'track_fid' else 'routes'}", "t", "ogr")
        if not layer.isValid() or layer.fields().indexOf("name") < 0:
            return {}
        return {f.id(): str(f["name"]) for f in layer.getFeatures() if f["name"] not in (None, "")
                and str(f["name"]) != "NULL"}
