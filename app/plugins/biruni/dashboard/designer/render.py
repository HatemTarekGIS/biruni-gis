"""Painters of the designer's canvas: every card type drawn from its real data with QPainter (no web engine).

A painter gets the card's body rectangle in logical pixels, the definition of the card, its data (the same shapes as the
page gets, SPEC.md section 2) and a ``Look``. Everything that has a direction (bars, the ring, the gauge, the legend, the
text) starts at the reading start, so Arabic mirrors by itself. Colours are the page's own, theme by theme.
"""
import math

from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from ... import icons
from ...i18n import tr
from ...ui_kit import fmt

PAD = 12.0
HEAD = 22.0

_P = {
    "biruni-light": ("#F3F5F8", "#FFFFFF", "#F7F9FB", "#17212B", "#5F6B78", "#E3E8EE", "#0F6E8C", "#E8F3F7", "#1E8E3E",
                     "#C5221F", "#C77700", "#EEF2F5", "#FFFFFF", "#E3F1F6", "#0B4F66",
                     "#0F6E8C #E37B24 #2E9D57 #8D5CC7 #D64545 #C9A227 #3E8FD8 #7A8794"),
    "biruni-dark": ("#0D131A", "#151E28", "#1B2633", "#E7EDF3", "#93A1B0", "#253242", "#4CB6D8", "#173544", "#4CC07A",
                    "#F26B66", "#F1A43C", "#111A23", "#0D131A", "#1B2E3A", "#7FD3EE",
                    "#4CB6D8 #F29A4A #55C483 #B48AF0 #F26B66 #E4C55A #6FAEF2 #8E9AA7"),
    "desert": ("#F5EEE3", "#FFFBF5", "#FBF4EA", "#3A2A1C", "#806A55", "#EADCC8", "#B4652B", "#F7E6D6", "#5F8F3A",
               "#B23A2A", "#C98A12", "#F1E6D4", "#FFFBF5", "#FBEBD6", "#8A3F12",
               "#B4652B #D9A441 #6E8B3D #8C5A7A #B23A2A #4E7F8A #C9805A #9C8B78"),
    "ocean": ("#E9F2F7", "#FFFFFF", "#F3F8FB", "#0E2235", "#557086", "#D5E3EC", "#0B5FA5", "#E2EEF8", "#0E8C6E",
              "#C2364B", "#D28A00", "#DDEBF3", "#FFFFFF", "#E1F0FA", "#073E6E",
              "#0B5FA5 #16A3A3 #5FB0E8 #2E7D5B #E0715A #7A6FD1 #F0B33D #7E93A6"),
    "high-contrast": ("#000000", "#000000", "#0A0A0A", "#FFFFFF", "#E0E0E0", "#FFFFFF", "#FFD400", "#222222", "#3DFF7A",
                      "#FF5A5A", "#FFB000", "#000000", "#FFFFFF", "#202020", "#FFD400",
                      "#FFD400 #00E5FF #3DFF7A #FF7AE6 #FF5A5A #FFFFFF #7AA8FF #C0C0C0"),
    "tv-wall": ("#05080C", "#0C131B", "#111B25", "#F2F7FB", "#9AB0C2", "#1B2836", "#2EC4F1", "#0F2A38", "#38E08A",
                "#FF6B6B", "#FFC145", "#081018", "#05080C", "#0F2533", "#2EC4F1",
                "#2EC4F1 #FFC145 #38E08A #B98CFF #FF6B6B #5EF2D0 #FF9B5E #8BA0B3"),
}
_KEYS = ("bg", "surface", "surface2", "text", "muted", "line", "accent", "accent2", "good", "bad", "warn", "map", "mapline",
         "seq0", "seq1")
ICON_FOR = {"check": "check", "users": "users", "clock": "clock-hour-4", "alert": "alert-triangle", "map": "map-pin",
            "flag": "target", "chart": "chart-bar", "star": "star", "home": "home", "ruler": "ruler", "parcel": "layout-grid",
            "money": "currency", "camera": "photo", "pin": "map-pin"}


class Theme:
    """The colours of one of the page's themes."""

    def __init__(self, name):
        row = _P.get(name) or _P["biruni-light"]
        self.name = name if name in _P else "biruni-light"
        self.c = {k: QColor(v) for k, v in zip(_KEYS, row)}
        self.series = [QColor(x) for x in row[len(_KEYS)].split()]
        self.dark = self.c["bg"].lightness() < 128

    def __getitem__(self, k):
        return self.c[k]

    def pal(self, i):
        return self.series[i % len(self.series)]


class Look:
    """What a painter needs besides the card: the theme, the reading direction, the font, a size factor (the wall view
    is bigger), and where to get the picture of a map."""

    def __init__(self, theme, rtl=False, family="Segoe UI", fs=1.0, map_of=None, dpr=1.0):
        self.th = theme if isinstance(theme, Theme) else Theme(theme)
        self.rtl = rtl
        self.family = family
        self.fs = fs
        self.map_of = map_of
        self.dpr = dpr
        self._fonts = {}

    def font(self, px, bold=False):
        key = (round(px, 1), bold)
        f = self._fonts.get(key)
        if f is None:
            f = QFont(self.family)
            f.setPixelSize(max(6, int(round(px * self.fs))))
            f.setBold(bold)
            self._fonts[key] = f
        return f

    @property
    def start(self):
        return (Qt.AlignmentFlag.AlignRight if self.rtl else Qt.AlignmentFlag.AlignLeft) | Qt.AlignmentFlag.AlignAbsolute

    @property
    def end(self):
        return (Qt.AlignmentFlag.AlignLeft if self.rtl else Qt.AlignmentFlag.AlignRight) | Qt.AlignmentFlag.AlignAbsolute

    def at(self, base, x, y, w, h):
        """A rectangle ``x`` from the reading start of ``base`` (mirrored for Arabic)."""
        left = base.right() - x - w if self.rtl else base.left() + x
        return QRectF(left, base.top() + y, w, h)

    def x_start(self, base, x):
        return base.right() - x if self.rtl else base.left() + x


def okc(c, default):
    q = QColor(c) if isinstance(c, str) and c.startswith("#") else QColor()
    return q if q.isValid() else QColor(default)


def wcolor(w, value, th):
    """The card's colour; with thresholds the one for this value (the page's rule: below ``at`` takes the colour)."""
    st = w.get("style") or {}
    col = okc(st.get("color"), th["accent"])
    ths = [t for t in st.get("thresholds") or [] if isinstance(t, dict) and isinstance(t.get("at"), (int, float))]
    if value is not None and ths:
        ths.sort(key=lambda t: t["at"])
        if st.get("invert"):
            hit = [t for t in ths if value > t["at"]]
            hit = hit[-1] if hit else None
        else:
            hit = next((t for t in ths if value < t["at"]), None)
        if hit and QColor(hit.get("color", "")).isValid():
            col = QColor(hit["color"])
    return col


def alpha(c, a):
    q = QColor(c)
    q.setAlphaF(a)
    return q


def text(p, rect, s, look, px=12, bold=False, color=None, align=None, elide=True, wrap=False):
    """Draw ``s`` inside ``rect``; at the reading start unless ``align``; shortened with an ellipsis."""
    f = look.font(px, bold)
    p.setFont(f)
    p.setPen(color if color is not None else look.th["text"])
    s = str(s)
    flags = (align if align is not None else look.start) | Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute
    if wrap:
        p.drawText(rect, int(flags | Qt.TextFlag.TextWordWrap), s)
        return
    if elide:
        s = QFontMetricsF(f).elidedText(s, Qt.TextElideMode.ElideRight, max(1.0, rect.width()))
    p.drawText(rect, int(flags), s)


def width_of(s, look, px, bold=False):
    return QFontMetricsF(look.font(px, bold)).horizontalAdvance(str(s))


def ltr(s):
    """A number with its unit kept in reading order inside a right-to-left line."""
    return "\u2066" + str(s) + "\u2069"


def num(v, dec=0, compact=False):
    if v is None:
        return "—"
    if compact and abs(v) >= 10000:
        for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
            if abs(v) >= div:
                return fmt.number(v / div, 1) + suf
    return fmt.number(v, dec if dec else (0 if float(v) == int(v) else 2))


def _icon_pm(name, color, size, dpr):
    try:
        return icons.icon(ICON_FOR.get(name, name), color.name()).pixmap(int(size), int(size))
    except Exception:  # noqa: BLE001 - a missing glyph is only a missing picture
        return None


# ---- the card ---------------------------------------------------------------------------------------------------------------
def chrome(p, r, look, selected=False, hover=False):
    th = look.th
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(alpha(QColor(0, 0, 0), 0.05 if not th.dark else 0.25))
    p.drawRoundedRect(r.translated(0, 1.5), 10, 10)
    p.setBrush(th["surface"])
    p.setPen(QPen(th["line"], 1.0))
    p.drawRoundedRect(r, 10, 10)
    if selected:
        p.setPen(QPen(th["accent"], 2.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), 11, 11)
    elif hover:
        p.setPen(QPen(alpha(th["accent"], 0.55), 1.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(r, 10, 10)


def paint_card(p, r, w, data, look, selected=False, hover=False, phone=False):
    """The whole card: border, title, and the type's painter over its body."""
    th = look.th
    chrome(p, r, look, selected, hover)
    kind = w.get("type")
    title = (w.get("title") or "").strip()
    p.save()
    p.setClipRect(r.adjusted(1, 1, -1, -1))
    top = PAD
    if title and kind not in ("text", "filter"):
        text(p, look.at(r, PAD, 8, r.width() - 2 * PAD, HEAD - 6), title, look, 11.5, True, th["muted"])
        top = HEAD + 6
    body = QRectF(r.left() + PAD, r.top() + top, r.width() - 2 * PAD, max(0.0, r.height() - top - PAD * 0.8))
    if data is None:
        skeleton(p, body, look)
    elif data.get("error"):
        notice(p, body, look, "alert", tr("This card could not be drawn"), str(data["error"])[:80])
    elif data.get("hidden"):
        notice(p, body, look, "alert", tr("Hidden: too few features"), "")
    else:
        fn = PAINT.get(kind)
        if fn is not None and body.width() > 20 and body.height() > 10:
            fn(p, body, w, data, look)
    p.restore()


def skeleton(p, b, look):
    th = look.th
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(alpha(th["muted"], 0.14))
    y, wid = b.top() + 2, [0.55, 0.9, 0.7]
    for k in wid:
        if y + 9 > b.bottom():
            break
        p.drawRoundedRect(look.at(b, 0, y - b.top(), b.width() * k, 9), 4, 4)
        y += 17


def notice(p, b, look, icon, line1, line2):
    th = look.th
    pm = _icon_pm(icon, th["muted"], 22, look.dpr)
    y = b.top() + max(0.0, (b.height() - 56) / 2)
    if pm is not None:
        p.drawPixmap(QPointF(b.center().x() - 11, y), pm)
    text(p, QRectF(b.left(), y + 26, b.width(), 16), line1, look, 11, True, th["muted"], Qt.AlignmentFlag.AlignHCenter)
    if line2:
        text(p, QRectF(b.left(), y + 42, b.width(), 14), line2, look, 10, False, th["muted"], Qt.AlignmentFlag.AlignHCenter)


# ---- numbers ----------------------------------------------------------------------------------------------------------------
def paint_kpi(p, b, w, d, look):
    th = look.th
    st = w.get("style") or {}
    v = d.get("value")
    col = wcolor(w, v, th)
    dec = int(st.get("decimals") or 0)
    size = max(18.0, min(b.height() * 0.5, 38.0)) * (1.0 if look.fs <= 1.0 else 1.0)
    s = ltr(num(v, dec, compact=bool(st.get("compact"))))
    unit = st.get("unit") or ""
    f = look.font(size, True)
    wv = QFontMetricsF(f).horizontalAdvance(s)
    has_delta = d.get("delta") not in (None, 0) and d.get("prev") is not None
    vy = b.top() + (0 if has_delta else (b.height() - size * 1.35) / 2.0 - 2)
    vy = max(b.top(), min(vy, b.bottom() - size * 1.5))
    text(p, look.at(b, 0, vy - b.top(), min(b.width(), wv + 4), size * 1.4), s, look, size, True, th["text"], elide=False)
    if unit:
        text(p, look.at(b, wv + 8, vy - b.top() + size * 0.42, max(10.0, b.width() - wv - 8), size * 0.8), unit, look, 12, True,
             th["muted"])
    if has_delta:
        dv = d["delta"]
        up = dv > 0
        good = (up and not st.get("invert")) or (not up and st.get("invert"))
        c = th["good"] if good else th["bad"]
        label = ("▲ " if up else "▼ ") + num(abs(dv), dec)
        pw = width_of(label, look, 10.5, True) + 14
        pill = look.at(b, 0, vy - b.top() + size * 1.4 + 3, pw, 17)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha(c, 0.14))
        p.drawRoundedRect(pill, 8.5, 8.5)
        text(p, pill, label, look, 10.5, True, c, Qt.AlignmentFlag.AlignHCenter)
    icon = st.get("icon")
    if icon and b.height() > 56:
        box = look.at(b, b.width() - 30, b.height() - 30, 30, 30)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha(col, 0.14))
        p.drawRoundedRect(box, 9, 9)
        pm = _icon_pm(icon, col, 18, look.dpr)
        if pm is not None:
            p.drawPixmap(QPointF(box.center().x() - 9, box.center().y() - 9), pm)
    tgt = st.get("target")
    if tgt and v is not None and b.height() > 70:
        frac = max(0.0, min(1.0, float(v) / float(tgt))) if float(tgt) else 0.0
        track = look.at(b, 0, b.height() - 12, b.width() * 0.8, 6)
        p.setBrush(th["surface2"])
        p.setPen(QPen(th["line"], 1))
        p.drawRoundedRect(track, 3, 3)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(look.at(b, 0, b.height() - 12, max(4.0, track.width() * frac), 6), 3, 3)


def paint_gauge(p, b, w, d, look):
    th = look.th
    st = w.get("style") or {}
    lo = float(d.get("min") or 0)
    hi = float(d.get("max") if d.get("max") is not None else 1)
    v = d.get("value")
    if hi <= lo:
        hi = lo + 1
    frac = 0.0 if v is None else max(0.0, min(1.0, (float(v) - lo) / (hi - lo)))
    col = wcolor(w, v, th)
    R = min(b.width() / 2 - 4, b.height() - 18)
    if R < 14:
        R = max(10.0, min(b.width(), b.height()) / 2 - 2)
    pen_w = max(6.0, R * 0.2)
    R -= pen_w / 2
    cx, cy = b.center().x(), b.top() + R + pen_w / 2 + 2
    rect = QRectF(cx - R, cy - R, 2 * R, 2 * R)
    track = QPainterPath()
    track.arcMoveTo(rect, 180)
    track.arcTo(rect, 180, -180)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(th["surface2"], pen_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawPath(track)
    arc = QPainterPath()
    if look.rtl:
        arc.arcMoveTo(rect, 0)
        arc.arcTo(rect, 0, 180 * frac)
    else:
        arc.arcMoveTo(rect, 180)
        arc.arcTo(rect, 180, -180 * frac)
    if frac > 0:
        p.setPen(QPen(col, pen_w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPath(arc)
    dec = int(st.get("decimals") or 0)
    s = ltr(num(v, dec) + ((" " + st["unit"]) if st.get("unit") else ""))
    fs = max(11.0, min(R * 0.42, 26.0))
    text(p, QRectF(cx - R * 0.8, cy - fs * 1.35 - 2, 1.6 * R, fs * 1.35), s, look, fs, True, th["text"],
         Qt.AlignmentFlag.AlignHCenter, elide=False)
    if R > 40:
        a, c = (look.end, look.start) if look.rtl else (look.start, look.end)
        text(p, QRectF(cx - R - 4, cy + 1, 2 * R * 0.3, 13), num(lo, 0, True), look, 9.5, False, th["muted"], Qt.AlignmentFlag.AlignLeft)
        text(p, QRectF(cx + R - 2 * R * 0.3 + 4, cy + 1, 2 * R * 0.3, 13), num(hi, 0, True), look, 9.5, False, th["muted"],
             Qt.AlignmentFlag.AlignRight)


# ---- groups -----------------------------------------------------------------------------------------------------------------
def _items(d):
    return [i for i in d.get("items") or [] if isinstance(i, dict)]


def paint_bar(p, b, w, d, look):
    th = look.th
    items = _items(d)
    if not items:
        return empty(p, b, look)
    st = w.get("style") or {}
    col = okc(st.get("color"), th["accent"])
    each = (w.get("options") or {}).get("colors") == "each"
    vals = [i.get("value") or 0 for i in items]
    top = max(vals + [1e-9])
    dec = int(st.get("decimals") or 0)
    horizontal = len(items) > 6 or max(len(str(i.get("label", ""))) for i in items) > 9 or b.height() < 70
    if horizontal:
        row = 20.0
        n = max(1, min(len(items), int((b.height() + 2) // row)))
        lab_w = min(b.width() * 0.34, max(46.0, max(width_of(i.get("label", ""), look, 11) for i in items[:n]) + 6))
        val_w = max(width_of(num(v, dec, True), look, 10.5, True) for v in vals[:n]) + 6
        bar_w = max(10.0, b.width() - lab_w - val_w - 12)
        for k, it in enumerate(items[:n]):
            y = k * row
            text(p, look.at(b, 0, y, lab_w, row), it.get("label", ""), look, 11, False, th["text"])
            tr_ = look.at(b, lab_w + 6, y + 5, bar_w, 10)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(th["surface2"])
            p.drawRoundedRect(tr_, 5, 5)
            frac = max(0.0, (it.get("value") or 0) / top)
            c = th.pal(k) if each else col
            p.setBrush(c)
            fill = look.at(b, lab_w + 6, y + 5, max(3.0, bar_w * frac), 10) if not it.get("hidden") else QRectF()
            p.drawRoundedRect(fill, 5, 5)
            text(p, look.at(b, lab_w + bar_w + 12, y, val_w, row), "—" if it.get("hidden") else num(it.get("value"), dec, True), look,
                 10.5, True, th["text"], look.end)
    else:
        n = len(items)
        gap = 8.0
        cw = (b.width() - gap * (n - 1)) / n
        base = b.bottom() - 16
        for k, it in enumerate(items):
            h = max(3.0, (base - b.top() - 14) * max(0.0, (it.get("value") or 0) / top))
            x = k * (cw + gap)
            box = look.at(b, x, base - h - b.top(), cw, h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(th.pal(k) if each else col)
            p.drawRoundedRect(box, 4, 4)
            text(p, look.at(b, x - 4, base - h - b.top() - 14, cw + 8, 13), num(it.get("value"), dec, True), look, 10, True, th["text"],
                 Qt.AlignmentFlag.AlignHCenter)
            text(p, look.at(b, x - 4, b.height() - 14, cw + 8, 14), it.get("label", ""), look, 10, False, th["muted"],
                 Qt.AlignmentFlag.AlignHCenter)


def paint_leaderboard(p, b, w, d, look):
    th = look.th
    items = _items(d)
    if not items:
        return empty(p, b, look)
    dec = int((w.get("style") or {}).get("decimals") or 0)
    top = max([i.get("value") or 0 for i in items] + [1e-9])
    row = 24.0
    for k, it in enumerate(items[:max(1, int((b.height() + 2) // row))]):
        y = k * row
        badge = look.at(b, 0, y + 3, 18, 18)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha(th.pal(0), 0.16 if k else 0.3))
        p.drawEllipse(badge)
        text(p, badge, str(k + 1), look, 10, True, th["text"], Qt.AlignmentFlag.AlignHCenter)
        val_w = width_of(num(it.get("value"), dec, True), look, 11, True) + 6
        lab_w = max(30.0, b.width() - 26 - val_w - 6)
        text(p, look.at(b, 26, y, lab_w, row), it.get("label", ""), look, 11.5, False, th["text"])
        text(p, look.at(b, 26 + lab_w + 6, y, val_w, row), num(it.get("value"), dec, True), look, 11, True, th["text"], look.end)
        frac = max(0.0, (it.get("value") or 0) / top)
        p.setBrush(alpha(th.pal(0), 0.5))
        p.drawRoundedRect(look.at(b, 26, y + row - 4, max(2.0, lab_w * frac), 2.5), 1.2, 1.2)


def paint_pie(p, b, w, d, look):
    th = look.th
    items = [i for i in _items(d) if (i.get("value") or 0) > 0 and not i.get("hidden")]
    if not items:
        return empty(p, b, look)
    total = sum(i["value"] for i in items)
    st = w.get("style") or {}
    size = min(b.height(), b.width() * (0.6 if b.width() > 150 else 0.95))
    box = look.at(b, 0, (b.height() - size) / 2, size, size)
    ring = size * (0.26 if (w.get("options") or {}).get("donut") is not False else 0.5)
    rect = box.adjusted(ring / 2, ring / 2, -ring / 2, -ring / 2)
    start = 90.0
    sign = 1 if look.rtl else -1
    for k, it in enumerate(items):
        span = 360.0 * it["value"] / total
        p.setPen(QPen(th.pal(k), ring, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        path = QPainterPath()
        path.arcMoveTo(rect, start)
        path.arcTo(rect, start, sign * max(span - 0.8, 0.5))
        p.drawPath(path)
        start += sign * span
    if (w.get("options") or {}).get("donut") is not False:
        text(p, box, num(total, int(st.get("decimals") or 0), True), look, max(11.0, size * 0.2), True, th["text"],
             Qt.AlignmentFlag.AlignHCenter, elide=False)
    lx = size + 14
    if b.width() - lx > 50:
        row = 18.0
        for k, it in enumerate(items[:max(1, int(b.height() // row))]):
            y = (b.height() - min(len(items), int(b.height() // row)) * row) / 2 + k * row
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(th.pal(k))
            p.drawRoundedRect(look.at(b, lx, y + 5, 8, 8), 2.5, 2.5)
            pct = ltr(f"{100.0 * it['value'] / total:.0f}%")
            pw = width_of(pct, look, 10.5, True) + 4
            text(p, look.at(b, lx + 14, y, b.width() - lx - 14 - pw, row), it.get("label", ""), look, 10.5, False, th["text"])
            text(p, look.at(b, b.width() - pw, y, pw, row), pct, look, 10.5, True, th["muted"], look.end)


def paint_progress(p, b, w, d, look):
    th = look.th
    items = _items(d)
    if not items:
        return empty(p, b, look)
    row = 28.0
    for k, it in enumerate(items[:max(1, int((b.height() + 2) // row))]):
        y = k * row
        done, tot = it.get("done") or 0, it.get("total") or 0
        text(p, look.at(b, 0, y, b.width() * 0.55, 14), it.get("label", ""), look, 11, False, th["text"])
        s = f"{num(done)} / {num(tot)}"
        text(p, look.at(b, b.width() * 0.55, y, b.width() * 0.45, 14), s, look, 10.5, True, th["muted"], look.end)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(th["surface2"])
        p.drawRoundedRect(look.at(b, 0, y + 17, b.width(), 7), 3.5, 3.5)
        p.setBrush(wcolor(w, 100.0 * done / tot if tot else 0, th) if (w.get("style") or {}).get("thresholds") else th["good"])
        p.drawRoundedRect(look.at(b, 0, y + 17, max(3.0, b.width() * (done / tot if tot else 0)), 7), 3.5, 3.5)


# ---- over time ----------------------------------------------------------------------------------------------------------------
def _points(d):
    out = []
    for s in d.get("series") or []:
        pts = [pt for pt in s.get("points") or [] if isinstance(pt, (list, tuple)) and len(pt) >= 2 and pt[1] is not None]
        out.append((str(s.get("name") or ""), pts))
    return out


def paint_line(p, b, w, d, look, spark=False, area=False):
    th = look.th
    series = _points(d)
    if not series or not any(pts for _n, pts in series):
        return empty(p, b, look)
    kind = d.get("x") or "number"
    keys = []
    if kind == "key":
        for _n, pts in series:
            for pt in pts:
                if str(pt[0]) not in keys:
                    keys.append(str(pt[0]))

    def X(v):
        return keys.index(str(v)) if kind == "key" else float(v)

    xs = sorted({X(pt[0]) for _n, pts in series for pt in pts})
    ys = [float(pt[1]) for _n, pts in series for pt in pts]
    lo, hi = min(ys + [0.0]) if min(ys) >= 0 and min(ys) < max(ys) * 0.5 else min(ys), max(ys)
    if hi <= lo:
        hi = lo + 1
    left = 0.0 if spark else 38.0
    bottom = 0.0 if spark else 16.0
    plot = QRectF(b.left() + (left if not look.rtl else 0), b.top() + 4, b.width() - left, b.height() - bottom - 6)
    x0, x1 = xs[0], xs[-1] if xs[-1] != xs[0] else xs[0] + 1

    def px(v):
        t = (X(v) - x0) / (x1 - x0)
        if look.rtl and kind == "key":
            t = 1 - t
        return plot.left() + plot.width() * t

    def py(v):
        return plot.bottom() - plot.height() * ((v - lo) / (hi - lo))
    if not spark:
        for val in _ticks(lo, hi):
            y = py(val)
            p.setPen(QPen(th["line"], 1))
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
            lab = QRectF(b.right() - left + 7, y - 7, left - 7, 14) if look.rtl else QRectF(b.left(), y - 7, left - 7, 14)
            text(p, lab, num(val, 0 if hi - lo >= 5 else 1, True), look, 9.5, False, th["muted"],
                 Qt.AlignmentFlag.AlignLeft if look.rtl else Qt.AlignmentFlag.AlignRight)
        shown = sorted({0, len(xs) - 1, len(xs) // 2})
        for n, k in enumerate(shown):
            if k < len(xs):
                v = xs[k]
                lab = _xlabel(v, kind, keys, look)
                cx = px(keys[int(v)] if kind == "key" else v)
                lx = cx - 28
                al = Qt.AlignmentFlag.AlignHCenter
                if cx - plot.left() < 30:
                    lx, al = plot.left(), Qt.AlignmentFlag.AlignLeft
                elif plot.right() - cx < 30:
                    lx, al = plot.right() - 56, Qt.AlignmentFlag.AlignRight
                text(p, QRectF(lx, b.bottom() - 13, 56, 13), lab, look, 9.5, False, th["muted"], al | Qt.AlignmentFlag.AlignAbsolute)
    for k, (name, pts) in enumerate(series):
        col = wcolor(w, None, th) if len(series) == 1 else th.pal(k)
        pts = sorted(pts, key=lambda pt: X(pt[0]))
        path = QPainterPath()
        for j, pt in enumerate(pts):
            pos = QPointF(px(pt[0]), py(float(pt[1])))
            path.moveTo(pos) if j == 0 else path.lineTo(pos)
        if area or spark or w.get("type") == "area":
            fill = QPainterPath(path)
            fill.lineTo(QPointF(px(pts[-1][0]), plot.bottom()))
            fill.lineTo(QPointF(px(pts[0][0]), plot.bottom()))
            fill.closeSubpath()
            g = QLinearGradient(0, plot.top(), 0, plot.bottom())
            g.setColorAt(0, alpha(col, 0.32))
            g.setColorAt(1, alpha(col, 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawPath(fill)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)
        if not spark and len(pts) <= 24:
            p.setBrush(th["surface"])
            for pt in pts:
                p.drawEllipse(QPointF(px(pt[0]), py(float(pt[1]))), 2.4, 2.4)


def _ticks(lo, hi):
    """Three or four round values between lo and hi."""
    raw = (hi - lo) / 3.0
    mag = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1.0
    r = raw / mag
    step = mag * (1 if r < 1.5 else 2 if r < 3.5 else 5 if r < 7.5 else 10)
    v = math.ceil(lo / step - 1e-9) * step
    out = []
    while v <= hi + 1e-9 and len(out) < 6:
        out.append(round(v, 10))
        v += step
    return out or [lo, hi]


def _xlabel(v, kind, keys, look):
    if kind == "key":
        return str(keys[int(v)])[:8]
    if kind == "time":
        import datetime

        try:
            return datetime.datetime.fromtimestamp(float(v)).strftime("%Y-%m")
        except (OverflowError, OSError, ValueError):
            return ""
    return num(v, 0, True)


def paint_area(p, b, w, d, look):
    paint_line(p, b, w, d, look, area=True)


def paint_spark(p, b, w, d, look):
    paint_line(p, b, w, d, look, spark=True)


# ---- lists --------------------------------------------------------------------------------------------------------------------
def paint_table(p, b, w, d, look):
    th = look.th
    cols = [c for c in d.get("columns") or [] if isinstance(c, dict)]
    rows = d.get("rows") or []
    if not cols:
        return empty(p, b, look)
    n = len(cols)
    first = 1.25 if n > 2 else 1.0
    unit = b.width() / (n - 1 + first)
    widths = [unit * (first if i == 0 else 1.0) for i in range(n)]

    def cell_rect(i, y, h):
        x = sum(widths[:i])
        return look.at(b, x, y, widths[i] - 4, h)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(th["surface2"])
    p.drawRoundedRect(QRectF(b.left(), b.top(), b.width(), 18), 4, 4)
    for i, c in enumerate(cols):
        text(p, cell_rect(i, 0, 18).adjusted(4, 0, 0, 0), c.get("label", ""), look, 10, True, th["muted"])
    y = 20.0
    for k, row in enumerate(rows):
        if y + 17 > b.height():
            break
        if isinstance(row, dict):
            continue
        if k % 2:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(alpha(th["surface2"], 0.6))
            p.drawRect(QRectF(b.left(), b.top() + y, b.width(), 17))
        for i, v in enumerate(row[:n]):
            s = "" if v is None else (num(v, 0 if float(v) == int(v) else 2) if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v))
            text(p, cell_rect(i, y, 17).adjusted(4, 0, 0, 0), s, look, 10.5, False, th["text"])
        y += 17


def paint_feed(p, b, w, d, look):
    th = look.th
    items = _items(d)
    if not items:
        return empty(p, b, look)
    row = 24.0
    for k, it in enumerate(items[:max(1, int(b.height() // row))]):
        y = k * row
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha(th.pal(k), 0.9))
        p.drawEllipse(look.at(b, 0, y + 8, 8, 8))
        text(p, look.at(b, 16, y, b.width() - 16, row), f"{it.get('who') or ''} {it.get('what') or ''}".strip(), look, 11, False, th["text"])


def paint_text(p, b, w, d, look):
    s = str(d.get("text") or (w.get("options") or {}).get("text") or "")
    bold = s.startswith("**")
    s = s.replace("**", "")
    p.setFont(look.font(14 if bold else 12, bold))
    text(p, b, s, look, 14 if bold else 12, bold, look.th["text"], wrap=True)


def paint_filter(p, b, w, d, look):
    th = look.th
    opts = [o for o in d.get("options") or [] if isinstance(o, dict)]
    x = 0.0
    p.setFont(look.font(10.5, True))
    lab = (w.get("title") or "") + ":"
    lw = min(b.width() * 0.3, width_of(lab, look, 10.5, True) + 6)
    text(p, look.at(b, 0, 0, lw, b.height()), lab, look, 10.5, True, th["muted"])
    x = lw + 6
    cur = set(map(str, d.get("current") or []))
    for o in [{"key": "", "label": tr("All"), "count": None}] + opts:
        s = o.get("label", "")
        cw = width_of(s, look, 10.5, False) + 18
        if x + cw > b.width():
            break
        on = (not cur and o.get("key") == "") or str(o.get("key")) in cur
        box = look.at(b, x, (b.height() - 20) / 2, cw, 20)
        p.setPen(QPen(th["accent"] if on else th["line"], 1))
        p.setBrush(th["accent"] if on else th["surface2"])
        p.drawRoundedRect(box, 10, 10)
        text(p, box, s, look, 10.5, False, QColor("#FFFFFF") if on and th["accent"].lightness() < 150 else (th["bg"] if on else th["text"]),
             Qt.AlignmentFlag.AlignHCenter)
        x += cw + 6


def paint_photos(p, b, w, d, look):
    th = look.th
    items = _items(d)
    total = d.get("total", len(items))
    side = max(24.0, min(b.height() - 16, 72.0))
    n = max(1, int((b.width() + 6) // (side + 6)))
    pm = _icon_pm("camera", th["muted"], 18, look.dpr)
    for k in range(min(n, max(len(items), 1))):
        box = look.at(b, k * (side + 6), 0, side, side)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha(th.pal(k), 0.16))
        p.drawRoundedRect(box, 8, 8)
        if pm is not None:
            p.drawPixmap(QPointF(box.center().x() - 9, box.center().y() - 9), pm)
    text(p, look.at(b, 0, side + 2, b.width(), 14), tr("{n} pictures").format(n=num(total)), look, 10.5, False, th["muted"])


# ---- maps ---------------------------------------------------------------------------------------------------------------------
def paint_map(p, b, w, d, look):
    pm = look.map_of(w, int(b.width()), int(b.height()), d) if look.map_of else None
    if pm is None:
        return skeleton(p, b, look)
    p.drawPixmap(b.topLeft(), pm)


def draw_shapes(size, shapes, layer_styles, look, dpr=1.0):
    """A QPixmap of map shapes (plain data from work.shapes_job) over the page's map colour."""
    th = look.th
    W, H = max(1, int(size[0])), max(1, int(size[1]))
    pm = QPixmap(int(W * dpr), int(H * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(th["map"])
    if not shapes or not shapes.get("bbox"):
        return pm
    x0, y0, x1, y1 = shapes["bbox"]
    sw, sh = max(x1 - x0, 1e-12), max(y1 - y0, 1e-12)
    k = min((W - 12) / sw, (H - 12) / sh)
    ox, oy = (W - sw * k) / 2, (H - sh * k) / 2

    def pt(x, y):
        px_ = ox + (x - x0) * k
        return QPointF(W - px_ if look.rtl else px_, H - (oy + (y - y0) * k))
    q = QPainter(pm)
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    for li, layer in enumerate(shapes.get("layers") or []):
        style = layer_styles[li] if li < len(layer_styles) else {}
        kind = layer.get("kind")
        cats = layer.get("cats") or []
        tiny = _is_tiny(layer, k, W, H, sw, sh)
        groups = {}
        for cat, parts in layer.get("items") or []:
            groups.setdefault(cat, []).append(parts)
        for cat, plist in groups.items():
            ci = cats.index(cat) if cat in cats else 0
            kindstyle = style.get("kind", "layer")
            if kindstyle == "single":
                col = okc(style.get("color"), th.pal(li))
            elif kindstyle == "graduated" and cat is not None:
                col = _lerp(th["seq0"], th["seq1"], _frac(cat, layer.get("range")))
            elif kindstyle == "categories":
                col = th.pal(ci)
            else:
                col = th.pal(li)
            op = style.get("opacity")
            path = QPainterPath()
            for parts in plist:
                for ring in parts:
                    if kind == "point":
                        for j in range(0, len(ring), 2):
                            path.addEllipse(pt(ring[j], ring[j + 1]), 3.0, 3.0)
                    else:
                        poly = [pt(ring[j], ring[j + 1]) for j in range(0, len(ring), 2)]
                        if len(poly) > 1:
                            path.moveTo(poly[0])
                            for pp in poly[1:]:
                                path.lineTo(pp)
                            if kind == "fill":
                                path.closeSubpath()
            if kind == "fill":
                q.setBrush(alpha(col, 0.12 if op is None and kindstyle == "single" and style.get("opacity") else (op if op is not None else 0.62)))
                q.setPen(QPen(col if tiny else okc(style.get("outline"), th["mapline"]), 1.0 if tiny else 0.8))
            elif kind == "line":
                q.setBrush(Qt.BrushStyle.NoBrush)
                q.setPen(QPen(col, 1.8))
            else:
                q.setBrush(alpha(col, 0.9))
                q.setPen(QPen(th["mapline"], 0.8))
            q.drawPath(path)
    q.end()
    return pm


def _is_tiny(layer, k, W, H, sw, sh):
    """True when most polygons of the layer would be only a pixel or two wide (the outline then takes the fill's colour)."""
    if layer.get("kind") != "fill":
        return False
    sizes = []
    for _cat, parts in (layer.get("items") or [])[:60]:
        for ring in parts[:1]:
            xs, ys = ring[0::2], ring[1::2]
            if xs:
                sizes.append(max(max(xs) - min(xs), max(ys) - min(ys)) * k)
    return bool(sizes) and sorted(sizes)[len(sizes) // 2] < 4.0


def _frac(v, rng):
    try:
        lo, hi = rng
        return max(0.0, min(1.0, (float(v) - lo) / (hi - lo))) if hi > lo else 0.5
    except (TypeError, ValueError):
        return 0.5


def _lerp(a, b, t):
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


def geojson_shapes(gj, value_of=None):
    """Plain shapes ({bbox, layers}) from GeoJSON polygons (the choropleth's data), drawn like a map layer."""
    items, xs, ys = [], [], []
    vals = []
    for f in (gj or {}).get("features") or []:
        g = f.get("geometry") or {}
        polys = g.get("coordinates") or []
        if g.get("type") == "Polygon":
            polys = [polys]
        elif g.get("type") != "MultiPolygon":
            continue
        rings = []
        for poly in polys:
            for ring in poly[:1]:
                flat = []
                for x, y in ring:
                    flat += [x, y]
                    xs.append(x)
                    ys.append(y)
                rings.append(flat)
        v = (f.get("properties") or {}).get("value")
        if v is not None:
            vals.append(v)
        items.append([v, rings])
    if not xs:
        return None
    lat = sum(ys) / len(ys)
    c = math.cos(math.radians(lat))
    for it in items:
        it[1] = [[(v * c if i % 2 == 0 else v) for i, v in enumerate(r)] for r in it[1]]
    return {"bbox": [min(xs) * c, min(ys), max(xs) * c, max(ys)],
            "layers": [{"kind": "fill", "items": items, "cats": [], "range": [min(vals), max(vals)] if vals else None}]}


def empty(p, b, look):
    text(p, b, tr("No data"), look, 11, False, look.th["muted"], Qt.AlignmentFlag.AlignCenter)


PAINT = {"kpi": paint_kpi, "gauge": paint_gauge, "bar": paint_bar, "pie": paint_pie, "leaderboard": paint_leaderboard,
         "progress": paint_progress, "line": paint_line, "area": paint_area, "sparkline": paint_spark, "table": paint_table,
         "feed": paint_feed, "text": paint_text, "filter": paint_filter, "photos": paint_photos, "map": paint_map,
         "choropleth": paint_map}
