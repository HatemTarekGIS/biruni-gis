"""Canvas positions are cached as two floats in the destination CRS."""
import math

from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject, QgsSettings
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QLineEdit, QToolTip

from ..i18n import tr
from ..ui_kit import fmt


class Address(QLineEdit):
    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar
        self.setPlaceholderText(tr("Paste a coordinate or a map link"))
        from .links import LIMIT
        self.setMaxLength(LIMIT + 1)
        self.returnPressed.connect(bar.travel)
        self.textEdited.connect(self.edited)
        self.previous = ""

    def edited(self, value):
        if self.bar.closed:
            return
        pasted = len(value) > len(self.previous) + 1
        self.previous = value
        if pasted:
            self.bar.travel()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.bar.end_address()
        else:
            super().keyPressEvent(event)


class Navigation:
    def setup_navigation(self):
        self.xy = None
        self.position = "…"
        self.advice = self.severity = ""
        self.style = QgsSettings().value(fmt.COORD_KEY, "dd")
        if self.style not in fmt.STYLES:
            self.style = "dd"
        self.mouse_timer = self.timer(50, self.tick)
        self.mouse_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.view_timer = self.timer(500, self.check_crs)
        c = self.canvas
        for signal, slot in ((c.xyCoordinates, self.moved), (c.scaleChanged, self.scale_changed),
                             (c.scaleLockChanged, self.scale_changed), (c.rotationChanged, self.rotation_changed),
                             (c.extentsChanged, self.view_changed), (c.destinationCrsChanged, self.crs_changed)):
            self.connections.connect(signal, slot)
        self.view_timer.start()

    def moved(self, point):
        if self.closed:
            return
        self.xy = point.x(), point.y()
        if not self.mouse_timer.isActive():
            self.mouse_timer.start()

    def scale_changed(self, *_):
        if not self.closed:
            self.refresh("scale")

    def rotation_changed(self, *_):
        if not self.closed:
            self.refresh("rotation")

    def view_changed(self):
        if not self.closed:
            self.view_timer.start()

    def crs_changed(self):
        if not self.closed:
            self.xy = None
            self.position = "…"
            self.check_crs()
            self.refresh("coords", "copy")

    def format_name(self):
        return {"dd": tr("Decimal degrees"), "dms": tr("Degrees, minutes, seconds"), "utm": "UTM"}[self.style]

    def cycle(self):
        self.style = fmt.STYLES[(fmt.STYLES.index(self.style) + 1) % len(fmt.STYLES)]
        QgsSettings().setValue(fmt.COORD_KEY, self.style)
        self.tick()

    def transform_point(self, point, reverse=False):
        src = self.canvas.mapSettings().destinationCrs()
        dst = QgsCoordinateReferenceSystem("EPSG:4326")
        if reverse:
            src, dst = dst, src
        if not src.isValid() or not dst.isValid():
            raise ValueError("Invalid CRS")
        return QgsCoordinateTransform(src, dst, QgsProject.instance()).transform(point)

    def tick(self):
        if self.closed:
            return
        try:
            if self.xy:
                p = self.transform_point(QgsPointXY(*self.xy))
                self.position = fmt.coord(p.x(), p.y(), self.style)
        except Exception:
            self.position = "…"
        self.refresh("coords", "copy")

    def check_crs(self):
        if self.closed:
            return
        from . import fitness
        crs = self.canvas.mapSettings().destinationCrs()
        try:
            centre = self.transform_point(self.canvas.center())
            rect = crs.bounds()
            bounds = None if rect.isEmpty() else (rect.xMinimum(), rect.yMinimum(), rect.xMaximum(), rect.yMaximum())
            self.severity, reason, percent = fitness.assess(crs.authid(), centre.x(), centre.y(), bounds,
                                                            crs.isGeographic(), crs.isValid(), crs.description())
            self.advice = tr(reason).format(p=fmt.count(percent or 0))
        except Exception:
            self.severity, self.advice = "warning", tr("Invalid coordinate system")
        self.refresh("crs")

    def begin_address(self):
        if self.editor is None:
            self.editor = Address(self)
            self.row.insertWidget(list(self.parts).index("coords"), self.editor)
        self.editor.clear()
        self.editor.previous = ""
        self.editor.show()
        self.fit()
        self.editor.setFocus()

    def end_address(self):
        if not self.closed:
            self.editor.hide()
            self.fit()

    def travel(self):
        if self.closed:
            return
        from . import links
        try:
            point, error = links.destination(self.editor.text(), self.canvas.mapSettings().destinationCrs())
            if point:
                lon, lat, zoom = point
                target = self.transform_point(QgsPointXY(lon, lat), reverse=True)
                if not (math.isfinite(target.x()) and math.isfinite(target.y())):
                    raise ValueError("Invalid position")
                self.canvas.setCenter(target)
                if zoom is not None:
                    dpi = self.canvas.mapSettings().outputDpi()
                    self.canvas.zoomScale(156543.033928 * max(.001, math.cos(math.radians(lat))) * dpi / .0254 / 2**zoom)
                self.canvas.refresh()
                self.end_address()
                return
        except Exception:
            error = links.INVALID
        QToolTip.showText(self.editor.mapToGlobal(self.editor.rect().topLeft()), tr(error), self.editor)
        self.editor.selectAll()
        self.editor.previous = ""
