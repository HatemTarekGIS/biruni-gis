"""Small mirrored controls, measured with the actual application font."""
from qgis.core import QgsProject
from qgis.PyQt.QtCore import QRect, Qt
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QAbstractButton

from .. import icons
from ..i18n import tr
from ..ui_kit import fmt
from . import feed

# Logical order starts at the engine message, with More at the outside edge.
ITEMS = {
    "edits": ("Save", "device-floppy"),
    "selection": ("Selection", "select"),
    "phones": ("Field Photos", "device-mobile"),
    "team": ("Team Room", "users"),
    "shared": ("What is shared now", "share"),
    "offline": ("No internet connection", "alert-triangle"),
    "snap": ("Snapping", "magnet"),
    "rotation": ("Rotation", "rotate"),
    "goto": ("Go to a coordinate or a map link…", "map-pin"),
    "coords": ("Coordinates", "crosshair"),
    "copy": ("Copy the coordinates", "copy"),
    "scale": ("Scale", "ruler"),
    "crs": ("Coordinate system", "world"),
    "more": ("More", "dots"),
}


class Segment(QAbstractButton):
    def __init__(self, bar, key):
        super().__init__(bar)
        self.bar, self.key = bar, key
        self.title = tr(ITEMS[key][0])
        self.setObjectName("BiruniStatus_" + key)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self.activate)
        self.failed = self.available = False
        self.full = self.dim = self.short = ""
        self.compact = False

    @property
    def widget(self):
        return self

    def needed(self):
        return self.available and not self.failed

    def activate(self):
        if not self.bar.closed:
            self.bar.activate(self.key)

    def refresh(self):
        if self.failed:
            return
        b, k = self.bar, self.key
        self.available = True
        text = dim = short = ""
        tip, glyph, tone = self.title, ITEMS[k][1], "accent"
        if k == "coords":
            text = b.position
            tip = b.format_name() + " · " + tr("Click to change the format")
        elif k == "copy":
            self.setEnabled(b.position != "…")
        elif k == "scale":
            text = fmt.isolate("1:" + fmt.count(round(b.canvas.scale())))
            if b.canvas.scaleLocked():
                glyph, tone = "lock", "brass"
                tip = tr("Lock the scale")
        elif k == "crs":
            crs = b.canvas.mapSettings().destinationCrs()
            text = crs.description() or tr("Invalid coordinate system")
            dim = fmt.isolate(crs.authid()) if crs.authid() else ""
            short = dim or self.title
            tip = " ".join((text, dim, b.advice)).strip()
            if b.severity == "warning":
                glyph, tone = "alert-triangle", "warning"
            elif b.severity == "info":
                tone = "brass"
        elif k == "rotation":
            angle = b.canvas.rotation()
            self.available = bool(angle)
            text = fmt.isolate(fmt.number(round(angle, 2)) + "°")
            tip = tr("Reset rotation")
        elif k == "snap":
            self.available = b.editable
            on = QgsProject.instance().snappingConfig().enabled()
            text = tr("Snapping on") if on else tr("Snapping off")
            if not on:
                tone = "text_dim"
        elif k == "edits":
            self.available = bool(b.dirty)
            text = tr("Unsaved edits, layers: {n}").format(n=fmt.count(b.dirty)) + " · " + self.title
            tone, short = "warning", self.title
            tip = text
        elif k == "selection":
            self.available = bool(b.count)
            text = tr("{n} selected").format(n=fmt.count(b.count))
            short = text
            dim = "· " + b.total if b.total else ""
            tip = tr("Calculate total") if b.manual else (text + " " + dim).strip()
        elif k in ("phones", "team"):
            self.available = k in feed.current
            f = feed.current.get(k, {})
            if k == "phones":
                text = tr("Phones connected: {n} · photos today: {k}").format(
                    n=fmt.count(f.get("count", 0)), k=fmt.count(f.get("photos_today", 0)))
            else:
                text = tr("In the team room: {n}").format(n=fmt.count(f.get("members", 0)))
        elif k == "shared":
            n = feed.current.get(k, {}).get("count", 0)
            self.available = n > 0
            text = tr("Shared: {n}").format(n=fmt.count(n))
            short = fmt.count(n)
            tip = tr("What is shared now")
        elif k == "offline":
            # what is published stays online whether this computer is connected or not
            self.available = b.offline and bool(set(feed.current) - {"shared"} or b.online_layers)
            text, tone = self.title, "warning"
        self.full, self.dim, self.short = text, dim, short
        self.glyph, self.tone = glyph, tone
        self.setAccessibleName((self.title + " " + text + " " + dim).strip())
        self.setToolTip(tip)
        self.update()

    def width_for(self, compact=False):
        fm = self.fontMetrics()
        main, dim = (self.short, "") if compact else (self.full, self.dim)
        width = 32 + (fm.horizontalAdvance(main) + 6 if main else 0)
        if dim:
            width += 6 + fm.horizontalAdvance(dim)
        return width + (16 if self.key == "scale" else 0)

    def paintEvent(self, event):
        if self.bar.closed or self.failed:
            return
        from ..ui_kit import draw
        t = self.bar.colors
        p = QPainter(self)
        draw.smooth(p)
        h = self.height()
        if self.underMouse() or self.isDown() or self.key == "edits":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["warning_soft" if self.key == "edits" else "accent_soft"]))
            p.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 5, 5)
        elif self.key not in ("copy", "coords"):
            p.fillRect(draw.visual(self, QRect(0, 6, 1, h - 12)), QColor(t["border"]))
        if self.hasFocus():
            draw.focus_ring(p, self.rect(), t)
        color = t[self.tone if self.isEnabled() else "icon_disabled"]
        icons.icon(self.glyph, color).paint(p, draw.visual(self, QRect(8, (h - 16) // 2, 16, 16)))
        x = 30
        for label, pen in ((self.short if self.compact else self.full, "text"),
                           ("" if self.compact else self.dim, "text_dim")):
            if label:
                w = self.fontMetrics().horizontalAdvance(label)
                p.setPen(QColor(t[pen]))
                p.drawText(draw.visual(self, QRect(x - 2, 0, w + 4, h)), Qt.AlignmentFlag.AlignCenter, label)
                x += w + 6
        if self.key == "scale":
            icons.icon("chevron-down", t["text_dim"]).paint(
                p, draw.visual(self, QRect(x, (h - 12) // 2, 12, 12)))
        p.end()
