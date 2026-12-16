"""Selection facts across vector layers. Never send a live layer to a task."""
from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsDistanceArea, QgsFeatureRequest,
                       QgsProject)

from ..i18n import tr
from ..ui_kit import fmt, safe


def measure(items, feedback=None):
    totals = {}
    for snap, ids in items:
        distance = QgsDistanceArea()
        distance.setSourceCrs(QgsCoordinateReferenceSystem.fromWkt(snap.crs_wkt), snap.transform_context)
        distance.setEllipsoid("WGS84")
        fn = distance.measureLength if snap.geometry_kind == "line" else distance.measureArea
        request = QgsFeatureRequest().setFilterFids(ids).setNoAttributes()
        total = 0.0
        for i, feature in enumerate(snap.source.getFeatures(request)):
            if not i % 256 and feedback and feedback.isCanceled():
                return {}
            if feature.hasGeometry():
                total += fn(feature.geometry())
        totals[snap.geometry_kind] = totals.get(snap.geometry_kind, 0) + total
    return totals


class Selection:
    def setup_selection(self):
        self.connections.connect(self.canvas.selectionChanged, self.selection_changed)
        self.selection_timer = self.timer(150, self.recount)
        self.selection_changed()

    def selection_changed(self, *_):
        if self.closed:
            return
        if self.jobs:
            self.jobs.cancel()
        self.selection_timer.start()

    def recount(self, force=False):
        if self.closed or self.parts["selection"].failed:
            return
        try:
            count, ids = 0, []
            for layer in QgsProject.instance().mapLayers().values():
                if not hasattr(layer, "selectedFeatureCount"):
                    continue
                n = layer.selectedFeatureCount()
                count += n
                if n and layer.geometryType() in (Qgis.GeometryType.Line, Qgis.GeometryType.Polygon):
                    ids.append(layer.id())
            self.count = count
            self.total = ""
            self.manual = bool(ids and count > 200000 and not force)
            if ids and not self.manual:
                from ..ui_kit import sources
                items = []
                for lid in ids:
                    layer = safe.layer(lid)
                    if layer is not None:
                        items.append((sources.snapshot(layer), layer.selectedFeatureIds()))
                if count <= 2000:
                    return self.measured(0, measure(items))
                self.total = "…"
                if self.jobs is None:
                    from ..ui_kit.jobs import JobRunner
                    self.jobs = JobRunner(self, debounce_ms=0)
                    self.connections.connect(self.jobs.done, self.measured)
                    self.connections.connect(self.jobs.failed, self.failed)
                self.jobs.submit(measure, items, layer_ids=ids)
            self.refresh("selection")
        except Exception as exc:
            self.disable("selection", exc)

    def measured(self, gen, totals):
        if self.closed:
            return
        parts = []
        if "line" in totals:
            parts.append(tr("Total length {l}").format(l=fmt.length(totals["line"])))
        if "polygon" in totals:
            parts.append(tr("Total area {a}").format(a=fmt.area(totals["polygon"])))
        self.total = " · ".join(parts)
        self.refresh("selection")

    def failed(self, gen, message):
        if not self.closed:
            self.total = ""
            self.refresh("selection")
