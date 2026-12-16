"""The visual canvas: the dashboard as the viewer will see it, with real numbers, drawn with QPainter.

Three views of the same design: computer (12 columns), phone (two columns, the page's own flow) and wall (16:9, bigger
type). Only the computer view is edited; the others show what the same design becomes. Everything is laid out in logical
pixels and scaled to the widget, so the picture is the same at 900 px and at 1900 px, at 100 % and at 150 %.
"""
from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QCursor, QPainter, QPen
from qgis.PyQt.QtWidgets import QSizePolicy, QWidget

from ...i18n import tr
from ...ui_kit import draw
from . import render
from .state import COLUMNS

PAD, GAP = 12.0, 8.0
VIEWS = {"desktop": (780.0, 50.0), "phone": (390.0, 58.0), "wall": (1280.0, 0.0)}
WALL_H = 720.0
WALL_MIN_ROW = 34.0
HANDLE = 16.0
DRAG_START = 5


def cell_rect(view, rect, rows=0):
    """The logical rectangle (reading-start based) of grid cell ``rect`` = (x, y, w, h) in the computer or wall view."""
    W, row = VIEWS[view]
    if view == "wall":
        row = max(WALL_MIN_ROW, (WALL_H - 2 * PAD - (rows - 1) * GAP) / max(1, rows))
    cw = (W - 2 * PAD - (COLUMNS - 1) * GAP) / COLUMNS
    x, y, w, h = rect
    return QRectF(PAD + x * (cw + GAP), PAD + y * (row + GAP), w * cw + (w - 1) * GAP, h * row + (h - 1) * GAP)


def phone_flow(rects):
    """The page's phone flow: small cards (3 columns wide, 2 rows or less) take half a row, the rest a whole row, in the order
    of the definition (row, then column). Returns ({id: QRectF}, total height)."""
    W = VIEWS["phone"][0]
    half = (W - 2 * PAD - GAP) / 2
    out, y, slot, row_h = {}, PAD, 0, 0.0
    for wid, (x, yy, w, h) in sorted(rects.items(), key=lambda kv: (kv[1][1], kv[1][0], kv[0])):
        small = w <= 3 and h <= 2
        height = max(h, 1) * 58.0
        if small and slot == 1:
            out[wid] = QRectF(PAD + half + GAP, y, half, height)
            row_h = max(row_h, height)
            y += row_h + GAP
            slot, row_h = 0, 0.0
            continue
        if slot == 1:
            y += row_h + GAP
            slot, row_h = 0, 0.0
        if small:
            out[wid] = QRectF(PAD, y, half, height)
            slot, row_h = 1, height
        else:
            out[wid] = QRectF(PAD, y, W - 2 * PAD, height)
            y += height + GAP
    if slot == 1:
        y += row_h + GAP
    return out, y + PAD - GAP


class VisualCanvas(QWidget, draw.Themed):
    selected = pyqtSignal(str)          # the card chosen ("" = none)
    changed = pyqtSignal()              # the layout was changed and kept on the undo history
    delete_asked = pyqtSignal(str)
    duplicate_asked = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(tr("Dashboard canvas"))
        self.state = None
        self.view = "desktop"
        self.theme_name = "biruni-light"
        self.sel = ""
        self.hover = ""
        self.data = {}          # id -> data of the card (missing = still loading)
        self.shapes = {}        # id -> plain map shapes
        self._maps = {}
        self._geo = {}          # id -> QRectF on screen (device pixels of the widget)
        self._k = 1.0
        self._origin = QPointF()
        self._drag = None       # {id, mode, press, rect0, preview}
        self._look = None
        self._busy = False
        self.setMinimumHeight(240)

    # ---- what to show ---------------------------------------------------------------------------------------------------------
    def set_state(self, state):
        self.state = state
        self.sel = self.sel if state is not None and state.find(self.sel) else ""
        self._relayout()
        self.update()

    def set_view(self, view):
        if view in VIEWS and view != self.view:
            self.view = view
            self._drag = None
            self._relayout()
            self.update()

    def set_theme_name(self, name):
        if name != self.theme_name:
            self.theme_name = name
            self._maps.clear()
            self._look = None
            self.update()

    def set_data(self, data):
        """Replace the data of every card ({id: data}). A card with none is drawn as loading."""
        self.data = data
        self._maps.clear()
        self.update()

    def set_one(self, wid, d):
        self.data[wid] = d
        self._maps = {k: v for k, v in self._maps.items() if k[0] != wid}
        self.update()

    def set_shapes(self, shapes):
        self.shapes = shapes
        self._maps.clear()
        self.update()

    def select(self, wid):
        wid = wid if self.state is not None and self.state.find(wid) else ""
        if wid != self.sel:
            self.sel = wid
            self.selected.emit(wid)
            self.update()

    def refresh(self):
        self._relayout()
        self.update()

    # ---- geometry -------------------------------------------------------------------------------------------------------------
    def _rects(self):
        """The cards' grid rectangles now (the drag's preview while dragging)."""
        if self.state is None:
            return {}
        if self._drag and self._drag.get("preview"):
            return self._drag["preview"]
        return self.state.rects()

    def _logical(self):
        """({id: QRectF} in logical pixels, W, H) of the current view, mirrored for a right-to-left reading."""
        rects = self._rects()
        W = VIEWS[self.view][0]
        if self.view == "phone":
            out, H = phone_flow(rects)
        else:
            rows = max([r[1] + r[3] for r in rects.values()] + [1])
            out = {wid: cell_rect(self.view, r, rows) for wid, r in rects.items()}
            if self.view == "wall":
                row = cell_rect("wall", (0, rows - 1, 1, 1), rows)
                H = max(WALL_H, row.bottom() + PAD)
            else:
                H = (max([r.bottom() for r in out.values()] + [PAD])) + PAD
                H = max(H, 4 * VIEWS["desktop"][1])
        if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            out = {k: QRectF(W - r.right(), r.top(), r.width(), r.height()) for k, r in out.items()}
        return out, W, H

    def _scale(self, W, H):
        w, h = max(1, self.width()), max(1, self.height())
        if self.view == "wall":
            return min((w - 24) / W, (h - 24) / H)
        if self.view == "phone":
            return max(0.55, min(1.3, (w - 48) / W))
        return max(0.55, min(1.5, (w - 16) / W))

    def _relayout(self):
        """Fix the height the content needs (computer, phone) so the scroll area can scroll; the wall fills the viewport."""
        if self.state is None:
            return
        out, W, H = self._logical()
        if self.view == "wall":
            want = 0
        else:
            k = self._scale(W, H)
            want = int(H * k) + 28 + (36 if self.view == "phone" else 0)
        if want != self.minimumHeight():
            self.setMinimumHeight(max(160, want) if want else 160)
        self._place()

    def _place(self):
        """Where each card is on the screen now (for drawing and for the mouse)."""
        out, W, H = self._logical()
        k = self._scale(W, H)
        ox = (self.width() - W * k) / 2
        oy = 14.0 + (18.0 if self.view == "phone" else 0.0)
        if self.view == "wall":
            oy = (self.height() - H * k) / 2
        self._k = k
        self._origin = QPointF(ox, oy)
        self._geo = {wid: QRectF(ox + r.left() * k, oy + r.top() * k, r.width() * k, r.height() * k) for wid, r in out.items()}
        return out, W, H

    def sizeHint(self):
        return QSize(760, 420)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._relayout()

    # ---- drawing --------------------------------------------------------------------------------------------------------------
    def look(self):
        rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        name = self.theme_name
        fs = 1.22 if self.view == "wall" else 1.0
        lk = self._look
        if lk is None or lk.th.name != name or lk.rtl != rtl or lk.fs != fs:
            lk = render.Look(name, rtl, self.font().family(), fs, self.map_of)
            self._look = lk
        return lk

    def map_of(self, w, width, height, data):
        """The picture of a map card (made once, kept until the shapes, the size or the theme change)."""
        wid = w["id"]
        lk = self._look
        key = (wid, width, height, lk.th.name, lk.rtl)
        pm = self._maps.get(key)
        if pm is not None:
            return pm
        dpr = self.devicePixelRatioF() * self._k
        if w.get("type") == "choropleth":
            sh = render.geojson_shapes((data or {}).get("geojson"))
            styles = [{"kind": "graduated"}]
        else:
            sh = self.shapes.get(wid)
            if sh is None:
                return None
            styles = [{"kind": (L.get("style") or {}).get("kind", "single"), "color": (L.get("style") or {}).get("color"),
                       "opacity": (L.get("style") or {}).get("opacity")}
                      for L in (w.get("options") or {}).get("layers") or [{}]]
        pm = render.draw_shapes((width, height), sh, styles, lk, dpr)
        if len(self._maps) > 24:
            self._maps.clear()
        self._maps[key] = pm
        return pm

    def paintEvent(self, e):
        t = self.tk()
        p = QPainter(self)
        draw.smooth(p)
        p.fillRect(self.rect(), QColor(t["alt_base"]))
        if self.state is None:
            return
        out, W, H = self._place()
        lk = self.look()
        lk.dpr = self.devicePixelRatioF()
        th = lk.th
        k = self._k
        ox, oy = self._origin.x(), self._origin.y()
        p.save()
        p.translate(ox, oy)
        p.scale(k, k)
        if self.view == "phone":
            frame = QRectF(-14, -18, W + 28, H + 36)
            p.setPen(QPen(QColor(t["border"]), 1 / k))
            p.setBrush(QColor(t["window"]))
            p.drawRoundedRect(frame, 26, 26)
        p.setPen(QPen(QColor(t["border"]), 1 / k))
        p.setBrush(th["bg"])
        p.drawRoundedRect(QRectF(0, 0, W, H), 14 if self.view != "wall" else 4, 14 if self.view != "wall" else 4)
        p.setClipRect(QRectF(0, 0, W, H))
        order = [w for w in self.state.widgets() if w["id"] in out]
        order.sort(key=lambda w: w["id"] == self.sel)
        for w in order:
            r = out[w["id"]]
            if self._drag and self._drag["id"] == w["id"] and self._drag.get("rect"):
                continue
            render.paint_card(p, r, w, self.data.get(w["id"]), lk, w["id"] == self.sel, w["id"] == self.hover)
        if not order:
            render.text(p, QRectF(0, 0, W, H), tr("Add a component to start"), lk, 14, True, th["muted"], Qt.AlignmentFlag.AlignCenter)
        p.restore()
        if self._drag and self._drag.get("rect"):
            wid = self._drag["id"]
            w = self.state.find(wid)
            slot = self._geo.get(wid)
            if slot is not None:
                p.setPen(QPen(QColor(t["accent"]), 1.6, Qt.PenStyle.DashLine))
                p.setBrush(draw_alpha(t["accent"], 0.10))
                p.drawRoundedRect(slot, 10 * k, 10 * k)
            if w is not None:
                p.save()
                p.setOpacity(0.88)
                p.translate(ox, oy)
                p.scale(k, k)
                r = self._drag["rect"]
                render.paint_card(p, QRectF(r.x(), r.y(), r.width(), r.height()), w, self.data.get(wid), lk, True, False)
                p.restore()
        if self.sel and self.view == "desktop" and not (self._drag and self._drag.get("rect")) and self.sel in self._geo:
            g = self._geo[self.sel]
            hnd = self._handle_rect(g)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t["accent"]))
            p.drawRoundedRect(hnd.adjusted(3, 3, -3, -3), 3, 3)
        if self.hasFocus() and self.sel == "":
            draw.focus_ring(p, self.rect(), t, 4.0)

    def _handle_rect(self, g):
        s = HANDLE
        rtl = self.layoutDirection() == Qt.LayoutDirection.RightToLeft
        return QRectF(g.left() - 1 if rtl else g.right() - s + 1, g.bottom() - s + 1, s, s)

    # ---- the mouse ------------------------------------------------------------------------------------------------------------
    def _hit(self, pos):
        hit = ""
        for wid, g in self._geo.items():
            if g.contains(pos):
                hit = wid
        if self.sel in self._geo and self._geo[self.sel].contains(pos):
            hit = self.sel
        return hit

    def mousePressEvent(self, e):
        self.setFocus()
        pos = e.position()
        wid = self._hit(pos)
        self.select(wid)
        if wid and e.button() == Qt.MouseButton.LeftButton and self.view == "desktop":
            handle = self._handle_rect(self._geo[wid]).contains(pos)
            self._drag = {"id": wid, "mode": "size" if handle else "move", "press": pos, "rect0": self.state.rect(self.state.find(wid)),
                          "preview": None, "rect": None, "started": False}
        e.accept()

    def _cells(self, dx, dy):
        """The pointer's move in whole grid cells."""
        W, row = VIEWS["desktop"]
        cw = (W - 2 * PAD - (COLUMNS - 1) * GAP) / COLUMNS
        sx = (cw + GAP) * self._k
        sy = (row + GAP) * self._k
        if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            dx = -dx
        return int(round(dx / sx)), int(round(dy / sy))

    def mouseMoveEvent(self, e):
        pos = e.position()
        d = self._drag
        if d is None:
            h = self._hit(pos)
            if h != self.hover:
                self.hover = h
                self.update()
            handle = bool(h) and self.view == "desktop" and h == self.sel and self._handle_rect(self._geo[h]).contains(pos)
            self.setCursor(QCursor(Qt.CursorShape.SizeFDiagCursor if handle and self.layoutDirection() == Qt.LayoutDirection.LeftToRight
                                   else Qt.CursorShape.SizeBDiagCursor) if handle else QCursor(Qt.CursorShape.ArrowCursor))
            return
        delta = pos - d["press"]
        if not d["started"]:
            if abs(delta.x()) < DRAG_START and abs(delta.y()) < DRAG_START:
                return
            d["started"] = True
        cx, cy = self._cells(delta.x(), delta.y())
        x, y, w, h = d["rect0"]
        rect = [x + cx, y + cy, w, h] if d["mode"] == "move" else [x, y, w + cx, h + cy]
        rect = self._clamp(rect, d["mode"])
        d["preview"] = self.state.layout_with(d["id"], rect)
        L, _W, _H = self._logical_of(d["preview"], d["id"])
        if d["mode"] == "move":
            base = self._logical_of(self.state.rects(), d["id"])[0]
            d["rect"] = QRectF(base.left() + delta.x() / self._k, base.top() + delta.y() / self._k, base.width(), base.height())
        else:
            d["rect"] = QRectF(L)
        self._relayout()
        self.update()

    def _clamp(self, rect, mode):
        x, y, w, h = rect
        w = max(1, min(COLUMNS, w))
        h = max(1, min(40, h))
        if mode == "move":
            x = max(0, min(COLUMNS - w, x))
            y = max(0, y)
        else:
            x = max(0, min(COLUMNS - 1, x))
            w = min(w, COLUMNS - x)
        return [x, y, w, h]

    def _logical_of(self, rects, wid):
        saved = self._drag
        self._drag = {"preview": rects}
        out, W, H = self._logical()
        self._drag = saved
        return out[wid], W, H

    def mouseReleaseEvent(self, e):
        d, self._drag = self._drag, None
        if d is not None and d.get("started") and d.get("preview"):
            self.state.apply(d["preview"])
            if self.state.commit():
                self.changed.emit()
        self._relayout()
        self.update()
        e.accept()

    def leaveEvent(self, e):
        if self.hover:
            self.hover = ""
            self.update()

    def contextMenuEvent(self, e):
        e.ignore()

    # ---- the keyboard ---------------------------------------------------------------------------------------------------------
    def keyPressEvent(self, e):
        key = e.key()
        mods = e.modifiers()
        if self.state is None:
            return super().keyPressEvent(e)
        if key == Qt.Key.Key_Escape and self.sel:
            self.select("")
            return
        if not self.sel or self.view != "desktop":
            return super().keyPressEvent(e)
        if key == Qt.Key.Key_Delete:
            self.delete_asked.emit(self.sel)
            return
        if key == Qt.Key.Key_D and mods & Qt.KeyboardModifier.ControlModifier:
            self.duplicate_asked.emit(self.sel)
            return
        arrows = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if key in arrows:
            dx, dy = arrows[key]
            if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
                dx = -dx
            x, y, w, h = self.state.rect(self.state.find(self.sel))
            rect = [x, y, w + dx, h + dy] if mods & Qt.KeyboardModifier.ShiftModifier else [x + dx, y + dy, w, h]
            rect = self._clamp(rect, "size" if mods & Qt.KeyboardModifier.ShiftModifier else "move")
            if rect != [x, y, w, h]:
                self.state.apply(self.state.layout_with(self.sel, rect))
                if self.state.commit():
                    self.changed.emit()
                self._relayout()
                self.update()
            e.accept()
            return
        super().keyPressEvent(e)

    def focusNextPrevChild(self, nxt):
        """Tab walks through the cards (reading order) before it leaves the canvas."""
        if self.state is None or not self.state.widgets():
            return super().focusNextPrevChild(nxt)
        ids = [w["id"] for w in sorted(self.state.widgets(), key=self._reading)]
        i = ids.index(self.sel) if self.sel in ids else (-1 if nxt else len(ids))
        j = i + (1 if nxt else -1)
        if 0 <= j < len(ids):
            self.select(ids[j])
            return True
        if self.sel:
            self.select("")
        return super().focusNextPrevChild(nxt)

    @staticmethod
    def _reading(w):
        return (w.get("y", 0), w.get("x", 0), w["id"])

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.update()

    def teardown(self):
        self.state = None
        self.data = {}
        self.shapes = {}
        self._maps.clear()
        self._drag = None


def draw_alpha(color, a):
    c = QColor(color)
    c.setAlphaF(a)
    return c
