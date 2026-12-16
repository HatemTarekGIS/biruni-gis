"""Small painted widgets of the designer: the three-step stepper, the proposal card, the colour swatches."""
from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from ...i18n import tr
from ...ui_kit import draw, fmt
from ...ui_kit import tokens as tk
from ...ui_kit.draw import Themed, widget_font
from .. import templates_catalog as tc
from . import render

CARD_W, CARD_H = 292, 252


class Stepper(Themed, QWidget):
    """Three steps in a row, each a number in a circle and a word. A step already reached can be pressed to go back."""

    picked = pyqtSignal(int)

    def __init__(self, labels, parent=None):
        super().__init__(parent)
        self._labels = list(labels)
        self._cur = 0
        self._reach = 0
        self._hover = -1
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(46)
        self.setAccessibleName(tr("Steps"))

    def set_step(self, i, reach=None):
        self._cur = i
        self._reach = max(self._reach if reach is None else reach, i)
        self.update()

    def current(self):
        return self._cur

    def _cells(self):
        n = len(self._labels)
        w = self.width() / max(n, 1)
        return [draw.visual(self, QRectF(i * w, 0, w, self.height()).toRect()) for i in range(n)]

    def mouseMoveEvent(self, e):
        h = next((i for i, c in enumerate(self._cells()) if c.contains(e.position().toPoint())), -1)
        if h != self._hover:
            self._hover = h
            self.setCursor(Qt.CursorShape.PointingHandCursor if 0 <= h <= self._reach and h != self._cur else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def mouseReleaseEvent(self, e):
        h = next((i for i, c in enumerate(self._cells()) if c.contains(e.position().toPoint())), -1)
        if 0 <= h <= self._reach and h != self._cur:
            self.picked.emit(h)

    def keyPressEvent(self, e):
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(e.key())
        if step is None:
            return super().keyPressEvent(e)
        if self.isRightToLeft():
            step = -step
        j = self._cur + step
        if 0 <= j <= self._reach:
            self.picked.emit(j)

    def paintEvent(self, _e):
        t = self.tk()
        p = QPainter(self)
        draw.smooth(p)
        cells = self._cells()
        f = widget_font(self, bold=True)
        for i, c in enumerate(cells):
            on, done = i == self._cur, i < self._cur
            reachable = i <= self._reach
            col = QColor(t["accent"]) if (on or done) else QColor(t["text_dim"] if reachable else t["text_disabled"])
            cx = c.left() + 22 if not self.isRightToLeft() else c.right() - 22
            circle = QRectF(cx - 12, c.center().y() - 12, 24, 24)
            p.setPen(QPen(col, 1.6))
            p.setBrush(col if on else Qt.BrushStyle.NoBrush)
            p.drawEllipse(circle)
            p.setPen(QColor(t["accent_text"]) if on else col)
            p.setFont(f)
            p.drawText(circle, int(Qt.AlignmentFlag.AlignCenter), fmt.count(i + 1) if not done else "✓")
            p.setPen(QColor(t["text"]) if on else col)
            r = QRectF(circle.right() + 8, c.top(), c.width() - 60, c.height()) if not self.isRightToLeft() else \
                QRectF(c.left() + 8, c.top(), circle.left() - c.left() - 16, c.height())
            text = QFontMetrics(f).elidedText(self._labels[i], Qt.TextElideMode.ElideRight, int(r.width()))
            p.drawText(r, int(draw.start_align(self) | Qt.AlignmentFlag.AlignVCenter), text)
            if i < len(cells) - 1:
                p.setPen(QPen(QColor(t["border"]), 1.2))
                x = c.left() if self.isRightToLeft() else c.right()
                p.drawLine(QPointF(x, c.center().y() - 10), QPointF(x, c.center().y() + 10))
        if self.hasFocus():
            draw.focus_ring(p, self.rect(), t, 6.0)


class Swatches(Themed, QWidget):
    """A row of colour dots; one is chosen. ``chosen(hex)``."""

    chosen = pyqtSignal(str)

    def __init__(self, colors, parent=None):
        super().__init__(parent)
        self._colors = list(colors)
        self._cur = ""
        self._focus = 0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(28)
        self.setMouseTracking(True)
        self.setAccessibleName(tr("Colour"))

    def set_current(self, c):
        self._cur = (c or "").upper()
        self.update()

    def current(self):
        return self._cur

    def sizeHint(self):
        return QSize(len(self._colors) * 24 + 4, 28)

    def _rect(self, i):
        return draw.visual(self, QRectF(2 + i * 24, 2, 24, 24).toRect())

    def mouseReleaseEvent(self, e):
        for i, c in enumerate(self._colors):
            if self._rect(i).contains(e.position().toPoint()):
                self._cur = c.upper()
                self._focus = i
                self.update()
                self.chosen.emit(c)
                return

    def keyPressEvent(self, e):
        k = e.key()
        step = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(k)
        if step is not None:
            if self.isRightToLeft():
                step = -step
            self._focus = max(0, min(len(self._colors) - 1, self._focus + step))
            self.update()
        elif k in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            c = self._colors[self._focus]
            self._cur = c.upper()
            self.update()
            self.chosen.emit(c)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _e):
        t = self.tk()
        p = QPainter(self)
        draw.smooth(p)
        for i, c in enumerate(self._colors):
            r = self._rect(i)
            box = QRectF(r).adjusted(3.5, 3.5, -3.5, -3.5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(c))
            p.drawEllipse(box)
            if c.upper() == self._cur:
                p.setPen(QPen(QColor(t["text"]), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QRectF(r).adjusted(1, 1, -1, -1))
            if self.hasFocus() and i == self._focus:
                p.setPen(QPen(QColor(t["accent"]), 1.5, Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(QRectF(r).adjusted(-0.5, -0.5, 0.5, 0.5))


def _value_text(item):
    v, f = item.get("value"), item.get("fmt")
    if v is None:
        return "–"
    if f == "percent":
        return fmt.number(v, 0) + "%"
    if f == "count":
        return fmt.count(int(round(v)))
    if f == "number3":
        return fmt.number(v, 3)
    return render.num(v, 0 if abs(v) >= 100 else 1, compact=True)


class ProposalCard(Themed, QAbstractButton):
    """One proposed dashboard: its name, the layer it is made from, three real numbers, a small picture of the data, a picture
    of the map, and which of the layer's fields it uses and which it misses. A click chooses it."""

    def __init__(self, proposal, key, title, hint, parent=None):
        super().__init__(parent)
        self.p = proposal
        self.key = key
        self._title = title
        self._hint = hint
        self._thumb = None
        self._kbd = False
        self._over = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title)
        self.setAccessibleDescription(hint)
        self.setToolTip(hint)

    def sizeHint(self):
        return QSize(CARD_W, CARD_H)

    def set_thumb(self, pm):
        self._thumb = pm
        self.update()

    def enterEvent(self, e):
        self._over = True
        self.update()

    def leaveEvent(self, e):
        self._over = False
        self.update()

    def focusInEvent(self, e):
        self._kbd = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        self._kbd = False
        super().focusOutEvent(e)
        self.update()

    def thumb_size(self):
        return QSize(CARD_W // 2 - 14, 92)

    def paintEvent(self, _e):
        t = self.tk()
        dark = t["window"] == "#1B1F24"
        th = render.Theme("biruni-dark" if dark else "biruni-light")
        rtl = self.isRightToLeft()
        look = render.Look(th, rtl, self.font().family())
        p = QPainter(self)
        draw.smooth(p)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        ok = bool(self.p.get("eligible", True))
        p.setPen(QPen(QColor(t["accent"] if (self._over or self.hasFocus()) else t["border"]), 2.0 if self._over else 1.2))
        p.setBrush(QColor(t["card_hover"] if self._over else t["card"]))
        p.drawRoundedRect(r, 10, 10)
        if not ok:
            p.setOpacity(0.62)
        pad = 12.0
        inner = r.adjusted(pad, pad, -pad, -pad)
        tf = widget_font(self, bold=True, delta=1.5)
        p.setFont(tf)
        p.setPen(QColor(t["text"]))
        line = QRectF(inner.left(), inner.top(), inner.width(), 22)
        p.drawText(line, int(draw.start_align(self) | Qt.AlignmentFlag.AlignVCenter),
                   QFontMetrics(tf).elidedText(self._title, Qt.TextElideMode.ElideRight, int(line.width())))
        sf = widget_font(self, delta=-1)
        p.setFont(sf)
        p.setPen(QColor(t["text_dim"]))
        sub = QRectF(inner.left(), inner.top() + 22, inner.width(), 16)
        p.drawText(sub, int(draw.start_align(self) | Qt.AlignmentFlag.AlignVCenter),
                   QFontMetrics(sf).elidedText(self.p.get("layer_name", ""), Qt.TextElideMode.ElideRight, int(sub.width())))
        top = inner.top() + 46
        half = inner.width() / 2
        mini = QRectF(inner.right() - half + 4, top, half - 4, 92) if rtl else QRectF(inner.left(), top, half - 4, 92)
        pic = QRectF(inner.left(), top, half - 4, 92) if rtl else QRectF(inner.left() + half + 4, top, half - 4, 92)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(th["surface2"]))
        p.drawRoundedRect(mini, 8, 8)
        self._paint_mini(p, mini.adjusted(8, 8, -8, -8), look)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(th["map"]))
        p.drawRoundedRect(pic, 8, 8)
        if self._thumb is not None:
            p.save()
            clip = QPainterPath()
            clip.addRoundedRect(pic, 8, 8)
            p.setClipPath(clip)
            p.drawPixmap(pic.toRect(), self._thumb)
            p.restore()
        else:
            render.skeleton(p, pic.adjusted(8, 8, -8, -8), look)
        nums = self.p.get("numbers") or []
        ny = top + 100
        nw = inner.width() / max(len(nums), 1)
        for i, n in enumerate(nums[:3]):
            cell = QRectF(inner.right() - (i + 1) * nw if rtl else inner.left() + i * nw, ny, nw - 4, 40)
            p.setFont(widget_font(self, bold=True, delta=3))
            p.setPen(QColor(t["text"]))
            p.drawText(QRectF(cell.left(), cell.top(), cell.width(), 24), int(draw.start_align(self) | Qt.AlignmentFlag.AlignVCenter),
                       _value_text(n))
            p.setFont(sf)
            p.setPen(QColor(t["text_dim"]))
            lab = tr(tc.LABELS.get(n.get("key"), n.get("key", "")))
            p.drawText(QRectF(cell.left(), cell.top() + 24, cell.width(), 16), int(draw.start_align(self) | Qt.AlignmentFlag.AlignVCenter),
                       QFontMetrics(sf).elidedText(lab, Qt.TextElideMode.ElideRight, int(cell.width())))
        by = ny + 46
        used = self.p.get("uses") or []
        miss = self.p.get("missing") or []
        if not ok:
            txt, col = tr("Not enough fields for this one"), t["warning"]
        elif miss:
            txt, col = tr("Missing: {fields}").format(fields=", ".join(tr(tc.ROLE_NAMES.get(m, m)) for m in miss[:3])), t["text_dim"]
        else:
            txt, col = tr("Uses: {fields}").format(fields=", ".join(used[:3])), t["text_dim"]
        p.setFont(sf)
        p.setPen(QColor(col))
        box = QRectF(inner.left(), by, inner.width(), inner.bottom() - by)
        p.drawText(box, int(draw.start_align(self) | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                   QFontMetrics(sf).elidedText(txt, Qt.TextElideMode.ElideRight, int(box.width() * 2)))
        p.setOpacity(1.0)
        if self._kbd:
            draw.focus_ring(p, self.rect(), t, 10.0)

    def _paint_mini(self, p, b, look):
        mini = self.p.get("mini")
        th = look.th
        if not mini or not mini.get("items"):
            render.text(p, b, tr("No data"), look, 10, False, th["muted"], Qt.AlignmentFlag.AlignCenter)
            return
        items = mini["items"]
        kind = mini.get("kind")
        vals = [float(v) for _l, v in items]
        if kind == "donut":
            total = sum(vals) or 1.0
            size = min(b.width(), b.height())
            rect = QRectF(b.center().x() - size / 2 + 6, b.center().y() - size / 2 + 6, size - 12, size - 12)
            start = 90.0
            sign = 1 if look.rtl else -1
            for i, v in enumerate(vals):
                span = 360.0 * v / total
                p.setPen(QPen(th.pal(i), size * 0.2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                path = QPainterPath()
                path.arcMoveTo(rect, start)
                path.arcTo(rect, start, sign * max(span - 1.0, 0.5))
                p.drawPath(path)
                start += sign * span
        elif kind == "line" and len(vals) > 1:
            lo, hi = min(vals), max(vals)
            hi = hi if hi > lo else lo + 1
            path = QPainterPath()
            for i, v in enumerate(vals):
                x = b.left() + b.width() * (i / (len(vals) - 1))
                if look.rtl:
                    x = b.right() - (x - b.left())
                y = b.bottom() - b.height() * ((v - lo) / (hi - lo))
                path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(th["accent"], 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)
        else:
            n = min(len(vals), 6)
            top = max(vals[:n]) or 1.0
            gap = 5.0
            bw = (b.width() - gap * (n - 1)) / n
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(n):
                h = max(3.0, b.height() * vals[i] / top)
                x = b.right() - (i + 1) * bw - i * gap if look.rtl else b.left() + i * (bw + gap)
                p.setBrush(th.pal(i))
                p.drawRoundedRect(QRectF(x, b.bottom() - h, bw, h), 3, 3)


class BlankCard(Themed, QAbstractButton):
    """'Start empty' (and 'More proposals'): a plain card with a plus."""

    def __init__(self, title, hint, parent=None):
        super().__init__(parent)
        self._title, self._hint = title, hint
        self._over = False
        self._kbd = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title)
        self.setToolTip(hint)

    def sizeHint(self):
        return QSize(CARD_W, CARD_H)

    def enterEvent(self, e):
        self._over = True
        self.update()

    def leaveEvent(self, e):
        self._over = False
        self.update()

    def focusInEvent(self, e):
        self._kbd = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        self._kbd = False
        super().focusOutEvent(e)
        self.update()

    def paintEvent(self, _e):
        t = self.tk()
        p = QPainter(self)
        draw.smooth(p)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(QColor(t["accent"] if self._over else t["control_border"]), 1.4, Qt.PenStyle.DashLine))
        p.setBrush(QColor(t["card_hover"] if self._over else t["window"]))
        p.drawRoundedRect(r, 10, 10)
        c = r.center()
        p.setPen(QPen(QColor(t["accent"]), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(c.x() - 12, c.y() - 22), QPointF(c.x() + 12, c.y() - 22))
        p.drawLine(QPointF(c.x(), c.y() - 34), QPointF(c.x(), c.y() - 10))
        tf = widget_font(self, bold=True, delta=1.5)
        p.setFont(tf)
        p.setPen(QColor(t["text"]))
        p.drawText(QRectF(r.left() + 12, c.y() + 2, r.width() - 24, 24), int(Qt.AlignmentFlag.AlignCenter), self._title)
        sf = widget_font(self, delta=-1)
        p.setFont(sf)
        p.setPen(QColor(t["text_dim"]))
        p.drawText(QRectF(r.left() + 16, c.y() + 28, r.width() - 32, 44), int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
                                                                              | Qt.TextFlag.TextWordWrap), self._hint)
        if self._kbd:
            draw.focus_ring(p, self.rect(), t, 10.0)


def ui_dark(widget):
    return tk.ambient(widget)["window"] == "#1B1F24"
