"""A live share: the share server, the hidden host page and the map service, started and
stopped together. The map service answers the viewers' requests in Biruni's main thread:
it draws the map canvas's visible layers, with the project's styling and labels, in
EPSG:3857 for the view a viewer asks for; it reads the features under a tap; and it counts
the map's changes (edits, styles, layers shown or hidden) so viewers redraw their view.
"""
import json
import math
import time

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCsException, QgsExpression,
                       QgsExpressionContext, QgsExpressionContextUtils, QgsFeatureRequest, QgsGeometry,
                       QgsMapRendererParallelJob, QgsMapSettings, QgsPointXY, QgsProject,
                       QgsRasterLayer, QgsRectangle, QgsRenderContext, QgsVectorLayer,
                       QgsVectorLayerTemporalContext)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice, QObject, QRectF, QSize, QTimer
from qgis.PyQt.QtGui import QImage, QPainter

from ..field_photos import bridge
from .gate import APPROVE, Gate
from .scope import Scope
from .server import SHARE_PORT, ShareServer

MERC = QgsCoordinateReferenceSystem("EPSG:3857")
MERC_MAX = 20037508.342789244
MAX_FEATURES = 8       # features listed for one tap
MAX_FIELDS = 40        # attributes shown per feature
MAX_TEXT = 300         # characters per value
RUNNING = 2            # map images drawn at once
TAP_S = 0.15           # the longest one tap may search, in seconds
REST = 3               # after a piece of work for the viewers, Biruni has this many times as long for its user
PLAIN = ("", "TextEdit", "Range", "Hidden")  # widgets whose value is shown as it is
CHANGED = ("repaintRequested", "styleChanged", "rendererChanged", "dataChanged", "layerModified",
           "subsetStringChanged", "nameChanged")


class MapService(QObject):
    def __init__(self, canvas, server, attributes=True, parent=None):
        super().__init__(parent)
        self.canvas = canvas
        self.server = server
        self.attributes = attributes
        self.scope = Scope.load()     # the layers, columns and area the user chose for the viewers
        self.renders = 0
        self._running = []
        self._pending = []
        self._drawn = []      # finished images that are not packed yet
        self._rest_until = 0.0
        self._links = []
        self._layer_links = []
        self._leaving = set()  # ids of layers the project is about to delete
        self._last_bump = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._drain)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(700)
        self._debounce.timeout.connect(self._bump)

    def start(self):
        project = QgsProject.instance()
        for sig, slot in ((project.layersAdded, self._layers_changed), (project.layersWillBeRemoved, self._layers_leave),
                          (project.layersRemoved, self._layers_left), (self.canvas.layersChanged, self._layers_changed)):
            sig.connect(slot)
            self._links.append((sig, slot))
        self._watch()
        self._timer.start()

    def stop(self):
        self._timer.stop()
        self._debounce.stop()
        for sig, slot in self._links:
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._links = []
        self._unwatch()
        for job, rj in self._running:
            try:
                rj.cancelWithoutBlocking()
            except RuntimeError:
                pass
            job.finish(503)
        self._running = []
        for job in self._pending:
            job.finish(503)
        self._pending = []
        for job, _img, _ms in self._drawn:
            job.finish(503)
        self._drawn = []

    # ---- what changes the map --------------------------------------------------------
    def _watch(self):
        self._unwatch()
        for lyr in self.canvas.layers():
            if lyr.id() in self._leaving:
                continue
            for name in CHANGED:
                sig = getattr(lyr, name, None)
                if sig is not None and hasattr(sig, "connect"):
                    sig.connect(self.changed)
                    self._layer_links.append((lyr, sig))

    def _unwatch(self):
        for lyr, sig in self._layer_links:
            if sip.isdeleted(lyr):
                continue
            try:
                sig.disconnect(self.changed)
            except (TypeError, RuntimeError):
                pass
        self._layer_links = []

    def _layers_leave(self, layers):
        """Let go of the layers while they still exist: touching a deleted layer's signal ends Biruni."""
        self._leaving.update(x if isinstance(x, str) else x.id() for x in layers)
        self._unwatch()

    def _layers_left(self, *_a):
        self._leaving.clear()
        self._layers_changed()

    def _layers_changed(self, *_a):
        self._watch()
        self.changed()

    def changed(self, *_a):
        """Something on the map changed: viewers redraw, at most every 1.5 s."""
        self.scope.restyle()
        if not self._debounce.isActive():
            self._debounce.setInterval(max(700, int(1500 - (time.monotonic() - self._last_bump) * 1000)))
            self._debounce.start()

    def _bump(self):
        self._last_bump = time.monotonic()
        self.server.bump()

    # ---- the requests ------------------------------------------------------------------
    def _drain(self):
        """One piece of the viewers' work at a time, then a rest: however much they ask, Biruni stays usable."""
        now = time.monotonic()
        if now < self._rest_until and not self.server.stopping:
            return
        if self._step():
            self._rest_until = time.monotonic() + min(1.5, REST * (time.monotonic() - now))

    def _step(self):
        while not self.server.jobs.empty():
            job = self.server.jobs.get_nowait()
            if self.server.stopping:
                job.finish(503)
            elif job.cancelled:
                continue
            elif job.kind == "render":
                # only the newest view of a viewer is worth drawing
                for old in [j for j in self._pending if job.vid and j.vid == job.vid]:
                    old.finish(503)
                    self._pending.remove(old)
                self._pending.append(job)
            else:
                try:
                    body = self.info() if job.kind == "info" else self.identify(**job.args)
                    job.finish(200, json.dumps(body, ensure_ascii=False).encode("utf-8"))
                except Exception as e:  # noqa: BLE001 - a viewer's request never stops Biruni
                    job.finish(500, str(e).encode("utf-8", "replace")[:200], "text/plain")
                return True
        if self._drawn:
            self._pack(*self._drawn.pop(0))
            return True
        self._pending = [j for j in self._pending if not j.cancelled]
        busy = {j.vid for j, _r in self._running if j.vid}
        nxt = next((j for j in self._pending if j.vid not in busy), None)
        if nxt is not None and len(self._running) < RUNNING:
            self._pending.remove(nxt)
            self._render(nxt)
            return True
        return False

    def rescope(self):
        self.scope = Scope.load()
        self.changed()

    def layers(self):
        return [lyr for lyr in self.canvas.layers() if self.scope.allows(lyr)]

    def map_settings(self, a):
        ms = QgsMapSettings(self.canvas.mapSettings())
        layers = [lyr for lyr in ms.layers() if self.scope.allows(lyr)]
        ms.setLayers(layers)
        quiet = self.scope.overrides(layers)
        if quiet:
            ms.setLayerStyleOverrides({**ms.layerStyleOverrides(), **quiet})
        ms.setDestinationCrs(MERC)
        ms.setRotation(0)
        ms.setMagnificationFactor(1.0)
        ms.setDevicePixelRatio(1.0)
        ms.setOutputDpi(96 * a["d"])  # symbols and labels as big as on a normal screen
        ms.setOutputSize(QSize(a["pw"], a["ph"]))
        ms.setExtent(QgsRectangle(a["x0"], a["y0"], a["x1"], a["y1"]))
        ctx = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(None))
        ctx.appendScope(QgsExpressionContextUtils.mapSettingsScope(ms))   # @map_scale is the viewer's, not this PC's
        ms.setExpressionContext(ctx)
        return ms

    def _render(self, job):
        ms = self.map_settings(job.args)
        rj = QgsMapRendererParallelJob(ms)
        self._running.append((job, rj))
        rj.finished.connect(lambda: self._rendered(job, rj, ms))
        rj.start()

    def _rendered(self, job, rj, ms):
        self._running = [(j, r) for j, r in self._running if j is not job]
        if job.cancelled or job.done.is_set():
            return
        self._drawn.append((job, rj.renderedImage(), ms))

    def _pack(self, job, img, ms):
        if job.cancelled:
            return
        photo = any(isinstance(lyr, QgsRasterLayer) for lyr in ms.layers())
        e = ms.visibleExtent()
        if self.scope.area:
            img = self._only_area(img, e, ms)
        data = QByteArray()
        buf = QBuffer(data)
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        img.save(buf, "JPG" if photo else "PNG", 82 if photo else -1)
        buf.close()
        self.renders += 1
        job.finish(200, bytes(data), "image/jpeg" if photo else "image/png",
                   {"X-Extent": ",".join(f"{v:.3f}" for v in (e.xMinimum(), e.yMinimum(), e.xMaximum(),
                                                               e.yMaximum()))})

    def _only_area(self, img, e, ms):
        """The picture with everything outside the chosen area painted over."""
        r = self.scope.rect()
        kx, ky = img.width() / e.width(), img.height() / e.height()
        keep = QRectF((r.xMinimum() - e.xMinimum()) * kx, (e.yMaximum() - r.yMaximum()) * ky, r.width() * kx, r.height() * ky)
        out = QImage(img.size(), img.format())
        out.fill(ms.backgroundColor())
        p = QPainter(out)
        p.setClipRect(keep.intersected(QRectF(0, 0, img.width(), img.height())))
        p.drawImage(0, 0, img)
        p.end()
        return out

    def info(self):
        project = QgsProject.instance()
        title = project.title() or project.baseName() or ""
        layers = [lyr.name() for lyr in self.layers()]
        return {"title": title[:120], "extent": self.extent(), "layers": layers[:200], "v": self.server.version,
                "attrs": bool(self.attributes), "bg": self.canvas.mapSettings().backgroundColor().name()}

    def extent(self):
        """The canvas's view in EPSG:3857 (where the viewers start)."""
        ms = self.canvas.mapSettings()
        r = QgsRectangle(self.canvas.extent())
        crs = ms.destinationCrs()
        if crs.isGeographic():
            r = r.intersect(QgsRectangle(-180, -85, 180, 85))
        try:
            out = QgsCoordinateTransform(crs, MERC, QgsProject.instance()).transformBoundingBox(r)
        except QgsCsException:
            out = QgsRectangle()
        vals = [out.xMinimum(), out.yMinimum(), out.xMaximum(), out.yMaximum()]
        if self.scope.area:      # they start inside the part that was chosen
            inside = out.intersect(self.scope.rect()) if all(math.isfinite(v) for v in vals) else QgsRectangle()
            return list(self.scope.area) if inside.isEmpty() else [inside.xMinimum(), inside.yMinimum(),
                                                                   inside.xMaximum(), inside.yMaximum()]
        if out.isEmpty() or not all(math.isfinite(v) for v in vals):
            return [-MERC_MAX, -MERC_MAX / 2, MERC_MAX, MERC_MAX / 2]
        return [max(-MERC_MAX, vals[0]), max(-MERC_MAX, vals[1]), min(MERC_MAX, vals[2]), min(MERC_MAX, vals[3])]

    def identify(self, x, y, r, s=None):
        """The features near a point (EPSG:3857) that the viewer's map really draws, top layer first: nothing of a
        layer outside its scale range, nor of a category, rule or time that is switched off."""
        if not self.attributes:
            return {"off": True, "features": []}
        project = QgsProject.instance()
        s = s or max(r / 12, 1e-4)
        half = 128 * s   # a 256-pixel piece of the viewer's map: the same scale as its image
        ms = self.map_settings({"x0": x - half, "y0": y - half, "x1": x + half, "y1": y + half,
                                "pw": 256, "ph": 256, "d": 1})
        scale = ms.scale()
        restyled = self.canvas.mapSettings().layerStyleOverrides()
        limit = self.scope.rect()
        if limit is not None and not limit.contains(QgsPointXY(x, y)):
            return {"features": [], "more": False}
        probe = QgsGeometry.fromPointXY(QgsPointXY(x, y))
        area = QgsRectangle(x - r, y - r, x + r, y + r)
        end = time.monotonic() + TAP_S
        out, more = [], False
        for lyr in ms.layers():
            if not isinstance(lyr, QgsVectorLayer) or not lyr.isSpatial() or not lyr.isValid():
                continue
            if not lyr.isInScaleRange(scale) or lyr.opacity() <= 0 or lyr.id() in restyled:
                continue
            if lyr.renderer() is None or lyr.renderer().type() == "nullSymbol":
                continue
            if time.monotonic() > end:
                more = True
                break
            try:
                there = QgsCoordinateTransform(MERC, lyr.crs(), project).transformBoundingBox(area)
            except QgsCsException:
                continue
            back = QgsCoordinateTransform(lyr.crs(), MERC, project)
            req = QgsFeatureRequest().setFilterRect(there)
            times = lyr.temporalProperties()
            if ms.isTemporal() and times is not None and times.isActive():
                tc = QgsVectorLayerTemporalContext()
                tc.setLayer(lyr)
                if not times.isVisibleInTemporalRange(ms.temporalRange()):
                    continue
                when = times.createFilterString(tc, ms.temporalRange())
                if when:
                    req.setFilterExpression(when)
            rc = QgsRenderContext.fromMapSettings(ms)
            rc.expressionContext().appendScope(QgsExpressionContextUtils.layerScope(lyr))
            drawn = lyr.renderer().clone()
            drawn.startRender(rc, lyr.fields())
            hits = []
            try:
                for f in lyr.getFeatures(req):
                    if time.monotonic() > end:
                        more = True
                        break
                    rc.expressionContext().setFeature(f)
                    if not drawn.willRenderFeature(f, rc):
                        continue
                    g = QgsGeometry(f.geometry())
                    try:
                        g.transform(back)
                    except QgsCsException:
                        continue
                    if limit is not None and not g.intersects(limit):
                        continue
                    d = g.distance(probe)
                    if 0 <= d <= r:
                        hits.append((d, f))
            finally:
                drawn.stopRender(rc)
            hits.sort(key=lambda t: t[0])
            for _d, f in hits:
                if len(out) == MAX_FEATURES:
                    more = True
                    break
                out.append(self._describe(lyr, f))
            if more:
                break
        return {"features": out, "more": more}

    def _describe(self, lyr, f):
        from qgis.core import QgsApplication

        ctx = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(lyr))
        ctx.setFeature(f)
        title = ""
        if lyr.displayExpression() and self.scope.title_allowed(lyr):
            v = QgsExpression(lyr.displayExpression()).evaluate(ctx)
            title = "" if v is None else _text(v)
        attrs = []
        allowed = self.scope.shown_columns(lyr)
        formatters = QgsApplication.fieldFormatterRegistry()
        for idx, field in enumerate(lyr.fields()):
            if len(attrs) == MAX_FIELDS:
                break
            setup = lyr.editorWidgetSetup(idx)
            if setup.type() == "Hidden" or field.name() not in allowed:
                continue
            value = f.attribute(idx)
            if isinstance(value, (bytes, bytearray, QByteArray)):
                continue
            shown = value
            if setup.type() not in PLAIN:  # value maps, relations, dates, check boxes: as the form shows them
                try:
                    fmt = formatters.fieldFormatter(setup.type())
                    shown = fmt.representValue(lyr, idx, setup.config(), None, value)
                except Exception:  # noqa: BLE001 - the raw value then
                    pass
            attrs.append([lyr.attributeDisplayName(idx)[:80], _text(shown)])
        return {"layer": lyr.name()[:120], "title": title, "attrs": attrs}


def _text(v):
    if v is None or (hasattr(v, "isNull") and v.isNull()):
        return ""
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        v = int(v)
    s = v.toString() if hasattr(v, "toString") and not isinstance(v, str) else str(v)
    return s if len(s) <= MAX_TEXT else s[:MAX_TEXT - 1] + "…"


class LiveShare:
    """One share: its own new key (the link dies with it), the server, the hidden host and
    the map service. poll() reads what the host page reports."""

    def __init__(self, canvas, cert_folder, attributes=True, port=SHARE_PORT, entry=APPROVE, seconds=None):
        self.gate = Gate(entry)
        self.seconds = seconds   # how long the link works; None: until it is stopped
        self.canvas = canvas
        self.cert_folder = cert_folder
        self.port = port
        self.attributes = attributes
        self.server = self.host = self.maps = None
        self.key = None
        self.relays_up = 0
        self.project_closed = False
        self._bye = False
        self.started = 0.0

    def start(self):
        """Raises OSError when the port is busy or the hidden page cannot run."""
        self.server = ShareServer(self.cert_folder, self.port, self.gate, self.seconds)
        try:
            self.maps = MapService(self.canvas, self.server, self.attributes)
            self.maps.start()
            self.key = bridge.passing_key()      # this link dies with the share: its identity is not stored
            self.host = bridge.BridgeHost(self.server.url() + "host#" + bridge.host_frag(self.key))
        except Exception:
            self.stop()
            raise
        QgsProject.instance().aboutToBeCleared.connect(self._project_closing)
        self.started = time.monotonic()
        self.relays_up = 0

    def _project_closing(self):
        """The link was given out for this project: it never shows the next one. Nothing is answered from here on,
        and the panel ends the share at its next poll."""
        self.project_closed = True
        if self.server is not None:
            self.server.announce_stop("project")

    def url(self, lang="en"):
        from .viewer import share_url

        return share_url(self.key, lang)

    def set_attributes(self, on):
        self.attributes = bool(on)
        if self.maps is not None:
            self.maps.attributes = self.attributes

    def rescope(self):
        if self.maps is not None:
            self.maps.rescope()

    @property
    def viewers(self):
        return self.gate.watching() if self.server is not None else 0

    def set_lifetime(self, seconds):
        self.seconds = seconds
        if self.server is not None:
            self.server.set_lifetime(seconds)

    def expired(self):
        return self.server is not None and self.server.over()

    def running(self):
        return self.server is not None

    def poll(self):
        """[(kind, value)]: ("host", event dict) from the page, ("ended", detail) when it stopped."""
        out = []
        if self.server is not None:
            while not self.server.events.empty():
                kind, ev = self.server.events.get_nowait()
                t = ev.get("type")
                if t == "bye":
                    self._bye = True
                if t == "relays":
                    self.relays_up = int(ev.get("up") or 0)
                out.append((kind, ev))
        if self.host is not None:
            while not self.host.events.empty():
                kind, value = self.host.events.get_nowait()
                if kind == "ended" and self.server is not None:
                    out.append(("ended", (self.host.log or [str(value)])[-1][-160:]))
        return out

    def stop(self, wait=2.0):
        """Tells the viewers that sharing ended, then ends the host, the server and the map service."""
        try:
            QgsProject.instance().aboutToBeCleared.disconnect(self._project_closing)
        except (TypeError, RuntimeError):
            pass
        if self.server is not None and self.host is not None and self.host.running() and not self._bye:
            self.server.announce_stop("expired" if self.server.over() else "stopped")
            end = time.monotonic() + wait
            said = False
            while time.monotonic() < end and not said and self.host.running():
                try:
                    kind, ev = self.server.events.get(timeout=0.05)
                    said = ev.get("type") == "bye"
                except Exception:  # noqa: BLE001 - queue.Empty
                    pass
        if self.host is not None:
            self.host.stop()
            self.host = None
        if self.maps is not None:
            self.maps.stop()
            self.maps.deleteLater()
            self.maps = None
        if self.server is not None:
            try:
                self.server.stop()
            except OSError:
                pass
            self.server = None
        self.key = None
