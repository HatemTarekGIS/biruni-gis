"""Survey report (تقرير رفع مساحي) as an A4 PDF - one page per parcel, Arabic right to left.

A parcel with more corners, longer boundaries or longer notes than one sheet holds continues on further sheets.

Drawn with QPainter, so Arabic letters are joined and ordered by Qt's text
engine (the same on screen, in a PNG and in the PDF). Layout: title block,
parcel data, the parcel sketch with side lengths, corner numbers and north
arrow, the boundaries table, the corner coordinates, the area in figures and
words, notes, and boxes for the office stamp and the surveyor's signature."""
import math
import os
from dataclasses import dataclass, field

from qgis.PyQt.QtCore import QMarginsF, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import (QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QPageSize, QPainter, QPdfWriter,
                             QPen, QPolygonF, QTextOption)

A4_W, A4_H = 210.0, 297.0
MARGIN = 12.0
INK = QColor("#1b2733")
ACCENT = QColor("#1f4e79")
LIGHT = QColor("#e8eef5")
GRID = QColor("#9aa9b8")
_FAMILY = None


def font_family():
    """A font with Arabic letters: Arial / Tahoma / Segoe UI, registered from the Windows fonts folder when
    Qt does not list it (offscreen runs)."""
    global _FAMILY
    if _FAMILY:
        return _FAMILY
    wanted = ("Arial", "Tahoma", "Segoe UI")
    have = set(QFontDatabase.families())
    for fam in wanted:
        if fam in have:
            _FAMILY = fam
            return fam
    fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for fn in ("arial.ttf", "tahoma.ttf", "segoeui.ttf"):
        path = os.path.join(fonts, fn)
        if os.path.exists(path):
            fid = QFontDatabase.addApplicationFont(path)
            fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
            if fams:
                _FAMILY = fams[0]
                return _FAMILY
    _FAMILY = QFont().family()
    return _FAMILY


@dataclass
class ReportPage:
    title: str = "تقرير رفع مساحي"
    office: str = ""
    info: list = field(default_factory=list)          # [(label, value)] shown right to left, two per row
    pts: list = field(default_factory=list)           # parcel ring (projected), counter-clockwise
    corners: list = field(default_factory=list)       # [(no, x, y)]
    side_labels: dict = field(default_factory=dict)   # {"N": "شمالاً: شارع عرض 15م", ...}
    boundaries: list = field(default_factory=list)    # [(direction, length text, neighbour)]
    area: float = 0.0
    area_words: str = ""
    notes: str = ""
    engineer: str = ""
    qr_text: str = ""
    crs: str = ""
    date: str = ""


class _Pen:
    def __init__(self, painter, dpmm):
        self.p, self.k = painter, dpmm

    def r(self, x, y, w, h):
        return QRectF(x * self.k, y * self.k, w * self.k, h * self.k)

    def pt(self, x, y):
        return QPointF(x * self.k, y * self.k)

    def font(self, size, bold=False):
        f = QFont(font_family())
        f.setPointSizeF(size)
        f.setBold(bold)
        self.p.setFont(f)

    def text(self, x, y, w, h, s, size=9.0, bold=False, align="right", color=INK, rtl=True, wrap=True):
        self.font(size, bold)
        self.p.setPen(QPen(color))
        h_flag = {"right": Qt.AlignmentFlag.AlignRight, "left": Qt.AlignmentFlag.AlignLeft,
                  "center": Qt.AlignmentFlag.AlignHCenter}[align]
        opt = QTextOption(h_flag | Qt.AlignmentFlag.AlignVCenter)
        opt.setTextDirection(Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight)
        opt.setWrapMode(QTextOption.WrapMode.WordWrap if wrap else QTextOption.WrapMode.NoWrap)
        self.p.drawText(self.r(x, y, w, h), str(s), opt)

    def box(self, x, y, w, h, fill=None, color=GRID, width=0.25):
        self.p.setPen(QPen(color, width * self.k))
        self.p.setBrush(fill if fill is not None else Qt.BrushStyle.NoBrush)
        self.p.drawRect(self.r(x, y, w, h))
        self.p.setBrush(Qt.BrushStyle.NoBrush)

    def line(self, x1, y1, x2, y2, color=GRID, width=0.25):
        self.p.setPen(QPen(color, width * self.k))
        self.p.drawLine(self.pt(x1, y1), self.pt(x2, y2))


def _table(pen, x, y, w, header, rows, widths, row_h=6.0, size=8.0, rtl_cols=None, heights=None):
    """Table laid out right to left: the first column is the rightmost. Returns the bottom y."""
    rtl_cols = rtl_cols or [True] * len(header)
    xs, cur = [], x + w
    for frac in widths:
        cw = w * frac
        cur -= cw
        xs.append((cur, cw))
    pen.box(x, y, w, row_h, fill=ACCENT, color=ACCENT)
    for (cx, cw), h in zip(xs, header):
        pen.text(cx + 1, y, cw - 2, row_h, h, size, True, "center", QColor("white"))
    y += row_h
    for i, row in enumerate(rows):
        lines = max(1, max(math.ceil(len(str(v)) * size * 0.19 / max(cw - 2, 1)) for v, (_, cw) in zip(row, xs)))
        rh = heights[i] if heights else row_h * min(lines, 3)
        pen.box(x, y, w, rh, fill=LIGHT if i % 2 else None)
        for (cx, cw), v, rtl in zip(xs, row, rtl_cols):
            pen.text(cx + 1, y, cw - 2, rh, v, size, False, "right" if rtl else "center", rtl=rtl)
        for cx, _ in xs[:-1]:
            pen.line(cx, y, cx, y + rh)
        y += rh
    return y


def _sketch(pen, page, x, y, w, h):
    pen.box(x, y, w, h, color=INK, width=0.35)
    pen.text(x + 2, y + 1, w - 4, 6, "مخطط القطعة", 9, True, "right", ACCENT)
    pts = page.pts
    if len(pts) < 3:
        return
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
    margin = 24.0
    s = min((w - 2 * margin) / max(maxx - minx, 1e-6), (h - 2 * margin - 6) / max(maxy - miny, 1e-6))
    cx, cy = x + w / 2, y + 3 + h / 2

    def mp(p):
        return (cx + (p[0] - (minx + maxx) / 2) * s, cy - (p[1] - (miny + maxy) / 2) * s)

    poly = QPolygonF([pen.pt(*mp(p)) for p in pts])
    pen.p.setPen(QPen(INK, 0.5 * pen.k))
    pen.p.setBrush(QColor("#f3f7fb"))
    pen.p.drawPolygon(poly)
    pen.p.setBrush(Qt.BrushStyle.NoBrush)
    # side lengths, along each edge and outside it (the ring is counter-clockwise: outside is to the right)
    for i in range(len(pts)):
        a, b = mp(pts[i]), mp(pts[(i + 1) % len(pts)])
        dx, dy = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(dx, dy)
        if ln < 11:                                      # too short to carry its label: the table has it
            continue
        real = math.hypot(pts[(i + 1) % len(pts)][0] - pts[i][0], pts[(i + 1) % len(pts)][1] - pts[i][1])
        nx, ny = -dy / ln, dx / ln                       # screen y is down: outside of a CCW ring
        mx, my = (a[0] + b[0]) / 2 + nx * 3.2, (a[1] + b[1]) / 2 + ny * 3.2
        ang = math.degrees(math.atan2(dy, dx))
        if ang > 90 or ang < -90:
            ang += 180
        pen.p.save()
        pen.p.translate(pen.pt(mx, my))
        pen.p.rotate(ang)
        pen.font(7.5, True)
        pen.p.setPen(QPen(ACCENT))
        opt = QTextOption(Qt.AlignmentFlag.AlignCenter)
        pen.p.drawText(QRectF(-15 * pen.k, -2.5 * pen.k, 30 * pen.k, 5 * pen.k), f"{real:.2f} م", opt)
        pen.p.restore()
    # corner numbers (from the corner table: nearest ring point)
    for n, X, Y in page.corners:
        px, py = mp((X, Y)) if (X, Y) in pts else mp(min(pts, key=lambda q: math.hypot(q[0] - X, q[1] - Y)))
        pen.p.setPen(QPen(INK, 0.3 * pen.k))
        pen.p.setBrush(QColor("white"))
        pen.p.drawEllipse(pen.pt(px, py), 1.0 * pen.k, 1.0 * pen.k)
        pen.p.setBrush(Qt.BrushStyle.NoBrush)
        ox, oy = px - cx, py - cy
        d = math.hypot(ox, oy) or 1
        pen.text(px + ox / d * 3.5 - 3, py + oy / d * 3.5 - 2, 6, 4, str(n), 7, True, "center", INK, rtl=False)
    # neighbours around the sketch
    lab = page.side_labels
    pen.text(x + 20, y + 7, w - 40, 8, lab.get("N", ""), 8, False, "center")
    pen.text(x + 20, y + h - 9, w - 40, 8, lab.get("S", ""), 8, False, "center")
    for key, lx in (("E", x + w - 22), ("W", x + 2)):
        pen.text(lx, cy - 15, 20, 30, lab.get(key, ""), 7, False, "center")
    # north arrow
    ax, ay = x + 10, y + 12
    arrow = QPolygonF([pen.pt(ax, ay), pen.pt(ax + 2.5, ay + 8), pen.pt(ax, ay + 6), pen.pt(ax - 2.5, ay + 8)])
    pen.p.setPen(QPen(INK, 0.3 * pen.k))
    pen.p.setBrush(INK)
    pen.p.drawPolygon(arrow)
    pen.p.setBrush(Qt.BrushStyle.NoBrush)
    pen.text(ax - 4, ay + 8.5, 8, 4, "ش N", 7, True, "center", rtl=False)
    # approximate scale (the sketch is fitted to the box)
    denom = 1000.0 / s
    nice = next((v for v in (50, 100, 200, 250, 500, 1000, 1250, 2000, 2500, 5000, 10000, 25000, 50000)
                 if v >= denom), round(denom, -3))
    pen.text(x + 2, y + h - 6, 45, 5, f"مقياس تقريبي ‎1:{nice:,.0f}", 7, False, "left")


def _qr_image(text):
    try:
        from .. import vendor
        vendor.ensure_vendor()
        import io

        import segno
        buf = io.BytesIO()
        segno.make(text, error="m").save(buf, kind="png", scale=6, border=2)
        img = QImage()
        img.loadFromData(buf.getvalue())
        return None if img.isNull() else img
    except Exception:  # noqa: BLE001 - the QR code is optional
        return None


# ---- what goes on which sheet ---------------------------------------------------------------------------------------
_SEE_NEXT = "انظر الصفحة التالية"
_BOUND_HEAD = ["الاتجاه", "الطول (م)", "الحد / المجاور"]
_BOUND_W = [0.14, 0.18, 0.68]
_COORD_HEAD = ["النقطة", "الشرقي (E)", "الشمالي (N)"]
_INFO_LABEL = 30.0
_BOTTOM = A4_H - MARGIN - 6.0


def _lines(text, width_mm, size, bold=False):
    """How many lines ``text`` takes in a cell ``width_mm`` wide."""
    dpi = 300.0
    dev = QImage(1, 1, QImage.Format.Format_RGB32)
    dev.setDotsPerMeterX(int(round(dpi / 0.0254)))
    dev.setDotsPerMeterY(int(round(dpi / 0.0254)))
    font = QFont(font_family())
    font.setPointSizeF(size)
    font.setBold(bold)
    fm = QFontMetricsF(font, dev)
    box = QRectF(0, 0, max(width_mm * 0.97, 1.0) * dpi / 25.4, 1e7)
    flags = int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignRight)
    return max(1, int(round(fm.boundingRect(box, flags, str(text)).height() / fm.lineSpacing())))


def _text_h(lines, size):
    return lines * size * 0.44 + 1.4


def _info_rows(page):
    """The parcel data two pairs per row, each row as high as its longest value."""
    half = (A4_W - 2 * MARGIN) / 2
    info = list(page.info)
    rows = [info[i:i + 2] for i in range(0, len(info), 2)]
    return [(row, max(6.5, _text_h(max(_lines(v, half - _INFO_LABEL - 2, 8.5) for _, v in row), 8.5)))
            for row in rows]


def _bound_lines(row, w):
    return max(_lines(v, w * f - 2, 8.5) for v, f in zip(row, _BOUND_W))


def _split_boundaries(rows, per_row=8):
    """The boundaries as short rows: a side made of many pieces goes over several of them."""
    out = []
    for direction, lengths, names in rows:
        a, b = str(lengths).split(" + "), str(names).split(" + ")
        for i in range(0, max(len(a), len(b)), per_row):
            out.append((direction if not i else f"{direction} (تتمة)", " + ".join(a[i:i + per_row]),
                        " + ".join(b[i:i + per_row])))
    return out


def _notes_w():
    return A4_W - 2 * MARGIN - 72.0 - 48.0 - 4


def sheets(page):
    """The sheets of one parcel. The first has the sketch, the area and the signature; what it cannot hold whole goes
    on the following ones: the rest of the corners, the full boundaries, the full notes."""
    w = A4_W - 2 * MARGIN
    rows = [(str(n), f"{X:,.3f}", f"{Y:,.3f}") for n, X, Y in page.corners]
    bound_lines = [_bound_lines(r, w) for r in page.boundaries]
    bound_long = any(n > 3 for n in bound_lines) or sum(bound_lines) > 14
    notes_long = bool(page.notes) and _text_h(_lines(page.notes, _notes_w() - 2, 7.5), 7.5) > 20.0
    bound = [(r[0], _SEE_NEXT, _SEE_NEXT) for r in page.boundaries] if bound_long else list(page.boundaries)
    heights = [6.0 * (1 if bound_long else n) for n in bound_lines]
    y = MARGIN + 25 + sum(h for _, h in _info_rows(page)) + 3
    n_rows = len(rows)
    coord_row = 5.5 if n_rows <= 16 else 4.6
    fixed = 45.0 + 3 + (6 + 6.0 + sum(heights) + 3) + (6 + coord_row + 3) + 16 + 24
    room = max(1, int((_BOTTOM - y - fixed) / coord_row))        # corner rows in each of the two blocks
    fits = n_rows <= 8 and n_rows <= room or n_rows > 8 and math.ceil(n_rows / 2) <= room
    first = rows if fits else rows[:2 * max(1, room - 1)]        # a line is kept for "continued"
    out = [{"first": True, "rows": first, "more": not fits, "bound": bound, "heights": heights, "notes": not notes_long}]
    rest = rows[len(first):]
    bound_rest = _split_boundaries(page.boundaries) if bound_long else []
    bound_h = [max(6.0, _text_h(_bound_lines(r, w), 8.5)) for r in bound_rest]
    notes_rest = page.notes.split("\n") if notes_long else []
    # continuation sheets: boundaries, then notes, then corners
    top = MARGIN + 25 + 6.5 + 3
    limit = _BOTTOM - 20                                          # the signature line
    cur, y = None, limit
    i = 0
    while i < len(bound_rest) or notes_rest or rest:
        if cur is None:
            cur = {"first": False, "rows": [], "bound": [], "heights": [], "notes_text": ""}
            out.append(cur)
            y = top
        if i < len(bound_rest):
            head = 0 if cur["bound"] else 12.0
            if y + head + bound_h[i] > limit and y > top:
                cur = None
                continue
            y += head + bound_h[i]
            cur["bound"].append(bound_rest[i])
            cur["heights"].append(bound_h[i])
            i += 1
        elif notes_rest:
            take = []
            used = 9.4
            while notes_rest:
                h = _lines(notes_rest[0], w - 4, 8.5) * 8.5 * 0.42
                if y + used + h > limit and (take or y > top):
                    break
                used += h
                take.append(notes_rest.pop(0))
            if not take:
                cur = None
                continue
            cur["notes_text"] = "\n".join(take)
            cur["notes_h"] = used - 8.0
            y += used
        else:
            per_block = int((limit - y - 6 - 6.0 - 3) / 6.0 * 1.0)
            if per_block < 1:
                cur = None
                continue
            cur["rows"], rest = rest[:2 * per_block], rest[2 * per_block:]
            cur = None
    return out


def _title_block(painter, pen, page, sub_title=""):
    x0, w = MARGIN, A4_W - 2 * MARGIN
    y = MARGIN
    pen.box(x0, y, w, 22, fill=LIGHT, color=ACCENT, width=0.4)
    pen.text(x0 + w - 70, y + 2, 68, 8, page.office or "المكتب الهندسي", 11, True, "right", ACCENT)
    pen.text(x0 + w - 70, y + 11, 68, 8, f"\u200e{page.date}\u200e", 8, False, "right")
    pen.text(x0 + 40, y + 3, w - 110, 10, page.title + sub_title, 15, True, "center", INK)
    pen.text(x0 + 40, y + 13, w - 110, 7, page.crs, 7.5, False, "center", INK, rtl=False)
    qr = _qr_image(page.qr_text) if page.qr_text else None
    if qr is not None:
        painter.drawImage(pen.r(x0 + 2, y + 1, 20, 20), qr)


def _coord_table(pen, y, rows, row_h):
    """Corner rows in one or two blocks, the first on the right. Returns the bottom y."""
    x0, w = MARGIN, A4_W - 2 * MARGIN
    half = math.ceil(len(rows) / 2)
    blocks = [rows] if len(rows) <= 8 else [rows[:half], rows[half:]]
    bw = w if len(blocks) == 1 else (w - 4) / 2
    bottoms = []
    for i, b in enumerate(blocks):
        bx = x0 + w - (i + 1) * bw - (4 * i if i else 0)
        bottoms.append(_table(pen, bx, y, bw, _COORD_HEAD, b, [0.2, 0.4, 0.4], row_h, 8.0, [False, False, False]))
    return max(bottoms)


def _page_line(pen, page_no, pages):
    x0, w = MARGIN, A4_W - 2 * MARGIN
    pen.line(x0, A4_H - MARGIN - 4, x0 + w, A4_H - MARGIN - 4)
    pen.text(x0, A4_H - MARGIN - 4, w / 2, 4, f"{page_no} / {pages}", 7, False, "left", GRID, rtl=False)
    pen.text(x0 + w / 2, A4_H - MARGIN - 4, w / 2, 4, "أُعدّ ببرنامج Biruni GIS", 7, False, "right", GRID)


def _draw_continuation(painter, pen, page, sheet, page_no, pages):
    x0, w = MARGIN, A4_W - 2 * MARGIN
    _title_block(painter, pen, page, " (تتمة)")
    y = MARGIN + 25
    label, value = page.info[0] if page.info else ("", "")
    pen.box(x0, y, w, 6.5)
    pen.box(x0 + w - _INFO_LABEL, y, _INFO_LABEL, 6.5, fill=LIGHT)
    pen.text(x0 + w - _INFO_LABEL + 1, y, _INFO_LABEL - 2, 6.5, label, 8, True, "right")
    pen.text(x0 + 1, y, w - _INFO_LABEL - 2, 6.5, value, 8.5, False, "right")
    y += 9.5
    if sheet["bound"]:
        pen.text(x0, y, w, 6, "بيان الحدود والأطوال", 9.5, True, "right", ACCENT)
        y = _table(pen, x0, y + 6, w, _BOUND_HEAD, sheet["bound"], _BOUND_W, 6.0, 8.5, [True, False, True],
                   sheet["heights"]) + 3
    if sheet["notes_text"]:
        h = sheet["notes_h"]
        pen.text(x0, y, w, 6, "ملاحظات", 9.5, True, "right", ACCENT)
        pen.box(x0, y + 6, w, h)
        pen.text(x0 + 2, y + 6, w - 4, h, sheet["notes_text"], 8.5, False, "right")
        y += 6 + h + 2
    if sheet["rows"]:
        pen.text(x0, y, w, 6, "جدول إحداثيات نقاط القطعة (تتمة)", 9.5, True, "right", ACCENT)
        _coord_table(pen, y + 6, sheet["rows"], 6.0)
    foot = A4_H - MARGIN - 22
    pen.text(x0 + w - 110, foot, 110, 6, "المهندس المساح: " + (page.engineer or ""), 8.5, True, "right")
    pen.text(x0 + w - 110, foot + 8, 110, 6, "التوقيع: ..............................", 8.5, False, "right")
    pen.box(x0, foot, 48, 16, color=GRID)
    pen.text(x0, foot + 1, 48, 5, "ختم المكتب", 8, True, "center", GRID)
    _page_line(pen, page_no, pages)


def draw_page(painter, page, dpmm, page_no=1, pages=1, sheet=None):
    """One sheet of a parcel (``sheet``: an entry of ``sheets(page)``; the first one when not given)."""
    sheet = sheet or sheets(page)[0]
    pen = _Pen(painter, dpmm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    if not sheet["first"]:
        _draw_continuation(painter, pen, page, sheet, page_no, pages)
        return
    x0, w = MARGIN, A4_W - 2 * MARGIN
    _title_block(painter, pen, page)
    y = MARGIN + 25
    # parcel data, two pairs per row
    half = w / 2
    for row, rh in _info_rows(page):
        for j, (label, value) in enumerate(row):
            bx = x0 + w - (j + 1) * half
            pen.box(bx, y, half, rh)
            pen.box(bx + half - _INFO_LABEL, y, _INFO_LABEL, rh, fill=LIGHT)
            pen.text(bx + half - 29, y, 28, rh, label, 8, True, "right")
            pen.text(bx + 1, y, half - 32, rh, value, 8.5, False, "right")
        y += rh
    y += 3
    # sketch: whatever height is left once the tables below have their room
    n_rows = len(page.corners)
    rows = sheet["rows"]
    per_block = len(rows) if len(rows) <= 8 else math.ceil(len(rows) / 2)
    coord_row = 5.5 if n_rows <= 16 else 4.6
    more = 5.0 if sheet["more"] else 0.0
    below = (6 + 6.0 + sum(sheet["heights"]) + 3) + (6 + coord_row * (1 + per_block) + more + 3) + 16 + 24
    sketch_h = max(45.0, min(100.0, _BOTTOM - y - 3 - below))
    _sketch(pen, page, x0, y, w, sketch_h)
    y += sketch_h + 3
    # boundaries
    pen.text(x0, y, w, 6, "بيان الحدود والأطوال", 9.5, True, "right", ACCENT)
    y = _table(pen, x0, y + 6, w, _BOUND_HEAD, sheet["bound"], _BOUND_W, 6.0, 8.5, [True, False, True],
               sheet["heights"]) + 3
    # corner coordinates, in one or two blocks
    pen.text(x0, y, w, 6, "جدول إحداثيات نقاط القطعة", 9.5, True, "right", ACCENT)
    y = _coord_table(pen, y + 6, rows, coord_row)
    if sheet["more"]:
        pen.text(x0, y, w, 5, f"تتمة النقاط ({n_rows - len(rows)}) في الصفحة التالية", 8, True, "right", ACCENT)
        y += 5
    y += 3
    # area
    pen.box(x0, y, w, 13, fill=LIGHT, color=ACCENT, width=0.35)
    pen.text(x0 + 2, y + 0.5, w - 4, 6, f"المساحة: {page.area:,.2f} م²", 10, True, "right", INK)
    pen.text(x0 + 2, y + 6.5, w - 4, 6, page.area_words, 8.5, False, "right", INK)
    y += 16
    # signature (right), notes (middle), office stamp (left)
    foot_top = min(max(y, A4_H - MARGIN - 34), A4_H - MARGIN - 6 - 18)
    foot_h = A4_H - MARGIN - 6 - foot_top
    sig_w, stamp_w = 72.0, 48.0
    pen.box(x0 + w - sig_w, foot_top, sig_w, foot_h, color=GRID)
    pen.text(x0 + w - sig_w + 1, foot_top + 1, sig_w - 2, 6, "المهندس المساح: " + (page.engineer or ""), 8.5,
             True, "right")
    pen.text(x0 + w - sig_w + 1, foot_top + 9, sig_w - 2, 6, "التوقيع: ..............................", 8.5,
             False, "right")
    pen.text(x0 + w - sig_w + 1, foot_top + 17, sig_w - 2, 6, f"التاريخ: ‎{page.date}‎", 8.5, False,
             "right")
    notes_w = w - sig_w - stamp_w - 4
    pen.box(x0 + stamp_w + 2, foot_top, notes_w, foot_h, color=GRID)
    pen.text(x0 + stamp_w + 3, foot_top + 1, notes_w - 2, 5, "ملاحظات", 8, True, "right", ACCENT)
    if page.notes:
        pen.text(x0 + stamp_w + 3, foot_top + 6, notes_w - 2, foot_h - 7,
                 page.notes if sheet["notes"] else _SEE_NEXT, 7.5, False, "right")
    pen.box(x0, foot_top, stamp_w, foot_h, color=GRID)
    pen.text(x0, foot_top + 1, stamp_w, 5, "ختم المكتب", 8, True, "center", GRID)
    _page_line(pen, page_no, pages)


def write_pdf(path, pages, title="", creator="Biruni GIS"):
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))
    writer.setResolution(300)
    writer.setTitle(title or (pages[0].title if pages else ""))
    writer.setCreator(creator)
    painter = QPainter(writer)
    try:
        dpmm = writer.width() / A4_W
        planned = [(page, sheet) for page in pages for sheet in sheets(page)]
        for i, (page, sheet) in enumerate(planned):
            if i:
                writer.newPage()
            draw_page(painter, page, dpmm, i + 1, len(planned), sheet)
    finally:
        painter.end()
    return path


def render_png(path, page, dpi=110, sheet=0):
    """The same page as a picture (previews and checks)."""
    dpmm = dpi / 25.4
    img = QImage(int(A4_W * dpmm), int(A4_H * dpmm), QImage.Format.Format_RGB32)
    img.setDotsPerMeterX(int(dpmm * 1000))
    img.setDotsPerMeterY(int(dpmm * 1000))
    img.fill(QColor("white"))
    painter = QPainter(img)
    try:
        planned = sheets(page)
        draw_page(painter, page, dpmm, sheet + 1, len(planned), planned[sheet])
    finally:
        painter.end()
    img.save(path)
    return path
