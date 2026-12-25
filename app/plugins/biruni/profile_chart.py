"""Elevation profile chart rendered with QPainter (PNG, vector PDF, and interactive preview).

Zero external plotting libraries: works on any elevation profile sampled from a DEM raster,
with full Arabic / RTL layout and Biruni light/dark theming.
"""
import math
import os
from dataclasses import dataclass

from qgis.PyQt.QtCore import QMarginsF, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QLinearGradient,
                             QPageLayout, QPageSize, QPainter, QPainterPath, QPdfWriter, QPen)
from qgis.PyQt.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                                 QMessageBox, QPushButton, QVBoxLayout, QWidget)

from .i18n import is_rtl, tr
from .theme import TOKENS
from .version import APP_NAME
from .widgets import panel_qss, rtl_labels
from .safe_text import bar_text

SERIES_COLORS = ("#0E7C74", "#C2410C", "#1D5FA8", "#9A6E12", "#6D28D9", "#23763B")
SERIES_COLORS_DARK = ("#2CC5B4", "#FF8A3D", "#7DB7F0", "#DDB25C", "#B794F4", "#6CCB7A")


@dataclass
class ProfileSeries:
    name: str
    distances: list
    elevations: list


def series_from_rows(rows, names=None):
    """Group ``(line_id, distance_m, elevation_m)`` rows into a list of ProfileSeries."""
    grouped = {}
    order = []
    for lid, dist, elev in rows:
        if lid not in grouped:
            grouped[lid] = ([], [])
            order.append(lid)
        val = None if (elev is None or (isinstance(elev, float) and not math.isfinite(elev))) else float(elev)
        grouped[lid][0].append(float(dist))
        grouped[lid][1].append(val)
    names = names or {}
    out = []
    for i, lid in enumerate(order, 1):
        label = names.get(lid) or tr("Profile {n}").format(n=i)
        out.append(ProfileSeries(str(label), grouped[lid][0], grouped[lid][1]))
    return out


def _as_series(data, names=None):
    if not data:
        return []
    if isinstance(data[0], ProfileSeries):
        return list(data)
    return series_from_rows(data, names=names)


def nice_ticks(lo, hi, target=6):
    """Round axis ticks covering ``lo..hi``."""
    span = hi - lo
    if span <= 0 or not math.isfinite(span):
        base = lo if math.isfinite(lo) else 0.0
        return [base - 1.0, base, base + 1.0]
    raw = span / max(target, 2)
    exp = 10.0 ** math.floor(math.log10(raw))
    step = min((m * exp for m in (1, 2, 2.5, 5, 10)), key=lambda s: abs(math.log(s / raw)))
    start = math.floor(lo / step) * step
    end = math.ceil(hi / step) * step
    ticks = []
    v = start
    limit = 64
    while v <= end + step * 1e-6 and len(ticks) < limit:
        ticks.append(round(v, 8))
        v += step
    return ticks or [lo, hi]


def compute_stats(series_list):
    """Length, min/max elevation, total ascent (gain) and descent (loss) across all series."""
    valid_z = []
    max_dist = 0.0
    gain = 0.0
    loss = 0.0
    for s in series_list:
        if s.distances:
            max_dist = max(max_dist, max(s.distances))
        prev = None
        for z in s.elevations:
            if z is None or not math.isfinite(z):
                prev = None
                continue
            valid_z.append(z)
            if prev is not None:
                dz = z - prev
                if dz > 0:
                    gain += dz
                elif dz < 0:
                    loss += -dz
            prev = z
    if not valid_z:
        return {"valid_count": 0, "length": max_dist, "min_z": None, "max_z": None, "gain": 0.0, "loss": 0.0}
    return {
        "valid_count": len(valid_z),
        "length": max_dist,
        "min_z": min(valid_z),
        "max_z": max(valid_z),
        "gain": gain,
        "loss": loss,
    }


def _fmt_num(v, decimals=None):
    if decimals is not None:
        return f"{v:,.{decimals}f}"
    if abs(v - round(v)) < 1e-6:
        return f"{int(round(v)):,}"
    return f"{v:,.2f}".rstrip("0").rstrip(".")


def draw_profile_chart(painter, rect, data, title="", rtl=None, dark=False, names=None):
    """Draw the elevation profile chart inside ``rect`` using ``painter``.

    Raises ValueError when there are no valid elevation points to draw.
    """
    series_list = _as_series(data, names=names)
    stats = compute_stats(series_list)
    if stats["valid_count"] == 0:
        raise ValueError(tr("No elevation values to plot."))

    use_rtl = is_rtl() if rtl is None else bool(rtl)
    tok = TOKENS["dark" if dark else "light"]
    bg_color = QColor(tok["panel"] if dark else "#FFFFFF")
    plot_bg = QColor(tok["base"] if dark else "#FAFBFC")
    ink = QColor(tok["text"] if dark else "#1E252B")
    dim = QColor(tok["text_dim"] if dark else "#5B6670")
    grid_col = QColor(tok["border"] if dark else "#DDE2E7")
    axis_col = QColor(tok["control_border"] if dark else "#7D8790")
    palette = SERIES_COLORS_DARK if dark else SERIES_COLORS

    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.fillRect(rect, bg_color)

    w, h = rect.width(), rect.height()
    # Scale typography smoothly to the target surface (works for 72-dpi widgets and 300-dpi PDFs)
    unit = max(min(w / 900.0, h / 500.0), 0.55)
    font_family = "Tahoma" if use_rtl else "Segoe UI"

    def mkfont(pt, bold=False):
        f = QFont(font_family)
        f.setPixelSize(max(9, int(round(pt * unit))))
        f.setBold(bold)
        return f

    f_title = mkfont(17, bold=True)
    f_sub = mkfont(11)
    f_axis = mkfont(12, bold=True)
    f_tick = mkfont(10)
    f_mark = mkfont(10, bold=True)

    pad_x = 24.0 * unit
    pad_top = 18.0 * unit
    pad_bot = 16.0 * unit

    # Header: title + summary stats
    chart_title = title.strip() if title else tr("Elevation Profile")
    fm_title = QFontMetricsF(f_title)
    fm_sub = QFontMetricsF(f_sub)
    title_h = fm_title.height() + 4.0 * unit
    sub_h = fm_sub.height() + 8.0 * unit

    title_rect = QRectF(rect.left() + pad_x, rect.top() + pad_top, w - 2 * pad_x, title_h)
    sub_rect = QRectF(rect.left() + pad_x, title_rect.bottom() + 2.0 * unit, w - 2 * pad_x, sub_h)
    h_align = (Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute) if use_rtl \
        else (Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignAbsolute)

    painter.setFont(f_title)
    painter.setPen(ink)
    painter.drawText(title_rect, h_align | Qt.AlignmentFlag.AlignVCenter, chart_title)

    use_km = stats["length"] >= 5000.0
    len_text = (tr("{v} km").format(v=_fmt_num(stats["length"] / 1000.0, 2)) if use_km
                else tr("{v} m").format(v=_fmt_num(stats["length"], 1)))
    summary_parts = [
        tr("Length: {v}").format(v=len_text),
        tr("Min: {v} m").format(v=_fmt_num(stats["min_z"], 2)),
        tr("Max: {v} m").format(v=_fmt_num(stats["max_z"], 2)),
        tr("Gain: +{v} m").format(v=_fmt_num(stats["gain"], 1)),
        tr("Loss: -{v} m").format(v=_fmt_num(stats["loss"], 1)),
    ]
    painter.setFont(f_sub)
    painter.setPen(dim)
    painter.drawText(sub_rect, h_align | Qt.AlignmentFlag.AlignVCenter, "  |  ".join(summary_parts))

    # Compute data ranges and nice ticks
    x_scale = 0.001 if use_km else 1.0
    x_max_raw = max(stats["length"] * x_scale, 1e-6)
    x_ticks = nice_ticks(0.0, x_max_raw, target=7)
    x_lo, x_hi = 0.0, max(x_ticks[-1], x_max_raw)

    z_span = stats["max_z"] - stats["min_z"]
    z_pad = max(z_span * 0.12, 0.5)
    y_ticks = nice_ticks(stats["min_z"] - z_pad, stats["max_z"] + z_pad, target=6)
    y_lo, y_hi = y_ticks[0], y_ticks[-1]
    if y_hi <= y_lo:
        y_lo, y_hi = stats["min_z"] - 1.0, stats["max_z"] + 1.0

    # Legend height if multiple series
    show_legend = len(series_list) > 1
    legend_h = (fm_sub.height() + 12.0 * unit) if show_legend else 0.0

    # Plot margins
    fm_tick = QFontMetricsF(f_tick)
    fm_axis = QFontMetricsF(f_axis)
    max_y_label_w = max(fm_tick.horizontalAdvance(_fmt_num(v)) for v in y_ticks)
    y_axis_margin = max_y_label_w + fm_axis.height() + 26.0 * unit
    x_axis_margin = fm_tick.height() + fm_axis.height() + 26.0 * unit

    if use_rtl:
        left_m = pad_x + 14.0 * unit
        right_m = pad_x + y_axis_margin
    else:
        left_m = pad_x + y_axis_margin
        right_m = pad_x + 14.0 * unit

    plot_top = sub_rect.bottom() + 12.0 * unit + legend_h
    plot_bot = rect.bottom() - pad_bot - x_axis_margin
    plot_left = rect.left() + left_m
    plot_right = rect.right() - right_m
    plot = QRectF(plot_left, plot_top, max(plot_right - plot_left, 40.0), max(plot_bot - plot_top, 40.0))

    # Optional multi-series legend above the plot
    if show_legend:
        ly = sub_rect.bottom() + 6.0 * unit
        cx = plot.right() if use_rtl else plot.left()
        painter.setFont(f_sub)
        for idx, s in enumerate(series_list):
            col = QColor(palette[idx % len(palette)])
            tw = fm_sub.horizontalAdvance(s.name)
            sw = 18.0 * unit
            gap = 6.0 * unit
            item_w = sw + gap + tw + 16.0 * unit
            if use_rtl:
                x_text = cx - tw
                x_sw = x_text - gap - sw
                painter.setPen(QPen(col, 2.5 * unit))
                painter.drawLine(QPointF(x_sw, ly + fm_sub.height() / 2), QPointF(x_sw + sw, ly + fm_sub.height() / 2))
                painter.setPen(ink)
                painter.drawText(QRectF(x_text, ly, tw + 4, fm_sub.height()),
                                 Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, s.name)
                cx -= item_w
            else:
                painter.setPen(QPen(col, 2.5 * unit))
                painter.drawLine(QPointF(cx, ly + fm_sub.height() / 2), QPointF(cx + sw, ly + fm_sub.height() / 2))
                painter.setPen(ink)
                painter.drawText(QRectF(cx + sw + gap, ly, tw + 4, fm_sub.height()),
                                 Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, s.name)
                cx += item_w

    # Coordinate mappers (distance always increases left-to-right for standard engineering profiles,
    # or right-to-left if RTL; engineers read distance left->right or right->left; keeping left->right
    # with right-side Y-axis in RTL is clean and standard in Arabic engineering drawings)
    def px_x(d_val):
        t = (d_val - x_lo) / max(x_hi - x_lo, 1e-12)
        return plot.left() + t * plot.width()

    def px_y(z_val):
        t = (z_val - y_lo) / max(y_hi - y_lo, 1e-12)
        return plot.bottom() - t * plot.height()

    # Plot area background and frame
    painter.fillRect(plot, plot_bg)

    # Grid lines & ticks
    grid_pen = QPen(grid_col, 1.0 * unit, Qt.PenStyle.DashLine)
    axis_pen = QPen(axis_col, 1.2 * unit)
    painter.setFont(f_tick)

    for v in y_ticks:
        if v < y_lo - 1e-9 or v > y_hi + 1e-9:
            continue
        yy = px_y(v)
        painter.setPen(grid_pen)
        painter.drawLine(QPointF(plot.left(), yy), QPointF(plot.right(), yy))
        painter.setPen(dim)
        label = _fmt_num(v)
        if use_rtl:
            trect = QRectF(plot.right() + 8.0 * unit, yy - fm_tick.height() / 2,
                           max_y_label_w + 8.0 * unit, fm_tick.height())
            painter.drawText(trect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
        else:
            trect = QRectF(plot.left() - max_y_label_w - 12.0 * unit, yy - fm_tick.height() / 2,
                           max_y_label_w + 4.0 * unit, fm_tick.height())
            painter.drawText(trect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, label)

    for v in x_ticks:
        if v < x_lo - 1e-9 or v > x_hi + 1e-9:
            continue
        xx = px_x(v)
        painter.setPen(grid_pen)
        painter.drawLine(QPointF(xx, plot.top()), QPointF(xx, plot.bottom()))
        painter.setPen(dim)
        label = _fmt_num(v)
        lw = fm_tick.horizontalAdvance(label) + 8.0 * unit
        trect = QRectF(xx - lw / 2, plot.bottom() + 6.0 * unit, lw, fm_tick.height())
        painter.drawText(trect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, label)

    # Plot curves (clipped to plot rect)
    painter.save()
    painter.setClipRect(plot)
    single = len(series_list) == 1
    for idx, s in enumerate(series_list):
        col = QColor(palette[idx % len(palette)])
        # Break series into contiguous valid runs (NoData cells create honest gaps)
        runs = []
        cur = []
        for d, z in zip(s.distances, s.elevations):
            if z is None or not math.isfinite(z):
                if cur:
                    runs.append(cur)
                    cur = []
            else:
                cur.append(QPointF(px_x(d * x_scale), px_y(z)))
        if cur:
            runs.append(cur)

        for pts in runs:
            if len(pts) == 1:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(col)
                painter.drawEllipse(pts[0], 3.5 * unit, 3.5 * unit)
                continue
            path = QPainterPath(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            if single:
                fill_path = QPainterPath(path)
                fill_path.lineTo(QPointF(pts[-1].x(), plot.bottom()))
                fill_path.lineTo(QPointF(pts[0].x(), plot.bottom()))
                fill_path.closeSubpath()
                grad = QLinearGradient(0, plot.top(), 0, plot.bottom())
                c_top = QColor(col)
                c_top.setAlpha(75 if dark else 65)
                c_bot = QColor(col)
                c_bot.setAlpha(10)
                grad.setColorAt(0.0, c_top)
                grad.setColorAt(1.0, c_bot)
                painter.fillPath(fill_path, QBrush(grad))
            pen = QPen(col, 2.2 * unit)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
    painter.restore()

    # Highlight min and max points on single profile
    if single:
        s0 = series_list[0]
        valid_pairs = [(d, z) for d, z in zip(s0.distances, s0.elevations) if z is not None and math.isfinite(z)]
        if valid_pairs:
            p_max = max(valid_pairs, key=lambda p: p[1])
            p_min = min(valid_pairs, key=lambda p: p[1])
            painter.setFont(f_mark)
            for label_pt, col_hex, above in ((p_max, tok["accent"], True), (p_min, tok["amber"], False)):
                pt = QPointF(px_x(label_pt[0] * x_scale), px_y(label_pt[1]))
                mc = QColor(col_hex)
                painter.setPen(QPen(bg_color, 1.5 * unit))
                painter.setBrush(mc)
                painter.drawEllipse(pt, 4.2 * unit, 4.2 * unit)
                txt = tr("{v} m").format(v=_fmt_num(label_pt[1], 2))
                tw = QFontMetricsF(f_mark).horizontalAdvance(txt) + 8.0 * unit
                th = QFontMetricsF(f_mark).height()
                tx = min(max(pt.x() - tw / 2, plot.left() + 2), plot.right() - tw - 2)
                ty = (pt.y() - th - 6.0 * unit) if above else (pt.y() + 6.0 * unit)
                ty = min(max(ty, plot.top() + 2), plot.bottom() - th - 2)
                painter.setPen(mc)
                painter.drawText(QRectF(tx, ty, tw, th), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                                 txt)

    # Axes border
    painter.setPen(axis_pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(plot)

    # Axis titles
    painter.setFont(f_axis)
    painter.setPen(ink)
    x_title = tr("Distance (km)") if use_km else tr("Distance (m)")
    x_title_rect = QRectF(plot.left(), plot.bottom() + fm_tick.height() + 10.0 * unit,
                          plot.width(), fm_axis.height() + 4.0 * unit)
    painter.drawText(x_title_rect, Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, x_title)

    y_title = tr("Elevation (m)")
    painter.save()
    if use_rtl:
        cx = plot.right() + max_y_label_w + 18.0 * unit + fm_axis.height() / 2
        painter.translate(cx, plot.center().y())
        painter.rotate(90)
    else:
        cx = plot.left() - max_y_label_w - 18.0 * unit - fm_axis.height() / 2
        painter.translate(cx, plot.center().y())
        painter.rotate(-90)
    painter.drawText(QRectF(-plot.height() / 2, -fm_axis.height() / 2, plot.height(), fm_axis.height()),
                     Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, y_title)
    painter.restore()

    painter.restore()


def save_profile_png(path, data, title="", width=1400, height=780, rtl=None, dark=False, names=None):
    """Render the elevation profile chart to a PNG image."""
    img = QImage(int(width), int(height), QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.white)
    painter = QPainter(img)
    try:
        draw_profile_chart(painter, QRectF(0, 0, width, height), data, title=title, rtl=rtl, dark=dark, names=names)
    finally:
        painter.end()
    if not img.save(path, "PNG"):
        raise OSError(tr("Could not save the chart image: {p}").format(p=path))
    return path


def save_profile_pdf(path, data, title="", rtl=None, names=None):
    """Render the elevation profile chart to a vector A4 landscape PDF."""
    # Validate data before creating/overwriting the PDF file
    series_list = _as_series(data, names=names)
    if compute_stats(series_list)["valid_count"] == 0:
        raise ValueError(tr("No elevation values to plot."))
    writer = QPdfWriter(path)
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageOrientation(QPageLayout.Orientation.Landscape)
    writer.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)
    writer.setResolution(150)
    painter = QPainter(writer)
    try:
        draw_profile_chart(painter, QRectF(0, 0, writer.width(), writer.height()), series_list,
                           title=title, rtl=rtl, dark=False)
    finally:
        painter.end()
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        raise OSError(tr("Could not save the chart PDF: {p}").format(p=path))
    return path


class ProfileChartCanvas(QWidget):
    """Live QPainter widget displaying an elevation profile."""

    def __init__(self, series_list, title="", dark=False, parent=None):
        super().__init__(parent)
        self.series_list = _as_series(series_list)
        self.title = title
        self.dark = dark
        self.setMinimumSize(620, 360)

    def paintEvent(self, event):  # noqa: N802
        painter = QPainter(self)
        try:
            draw_profile_chart(painter, QRectF(self.rect()), self.series_list,
                               title=self.title, dark=self.dark)
        except ValueError as e:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, str(e))
        finally:
            painter.end()


class ProfileChartDialog(QDialog):
    """Biruni-styled preview and export window for an elevation profile chart (PNG & PDF)."""

    def __init__(self, rows_or_series, title="", plugin=None, parent=None):
        super().__init__(parent or (plugin.iface.mainWindow() if plugin and hasattr(plugin, "iface") else None))
        self.plugin = plugin
        self.series_list = _as_series(rows_or_series)
        self.setObjectName("BiruniProfileChart")
        self.setWindowTitle(tr("Elevation Profile Chart"))
        self.resize(860, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        lbl = QLabel(tr("Chart title"))
        lbl.setObjectName("Key")
        self.title_edit = QLineEdit(title or tr("Elevation Profile"))
        self.title_edit.textChanged.connect(self._on_title)
        top.addWidget(lbl)
        top.addWidget(self.title_edit, 1)
        root.addLayout(top)

        self.canvas = ProfileChartCanvas(self.series_list, title=self.title_edit.text(), dark=self._is_dark())
        root.addWidget(self.canvas, 1)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.png_btn = QPushButton(tr("Save as PNG…"))
        self.png_btn.setObjectName("Primary")
        self.png_btn.clicked.connect(lambda: self._save("png"))
        self.pdf_btn = QPushButton(tr("Save as PDF…"))
        self.pdf_btn.clicked.connect(lambda: self._save("pdf"))
        close_btn = QPushButton(tr("Close"))
        close_btn.clicked.connect(self.accept)
        btns.addWidget(self.png_btn)
        btns.addWidget(self.pdf_btn)
        btns.addStretch(1)
        btns.addWidget(close_btn)
        root.addLayout(btns)

        self.refresh_theme()

    def _is_dark(self):
        if self.plugin is not None and hasattr(self.plugin, "theme"):
            return self.plugin.theme.is_dark()
        return self.palette().window().color().lightness() < 128

    def refresh_theme(self):
        dark = self._is_dark()
        tok = self.plugin.theme.tokens() if (self.plugin is not None and hasattr(self.plugin, "theme")) \
            else TOKENS["dark" if dark else "light"]
        self.setStyleSheet(panel_qss(tok, "BiruniProfileChart"))
        self.canvas.dark = dark
        self.canvas.update()
        rtl_labels(self)

    def _on_title(self, text):
        self.canvas.title = text
        self.canvas.update()

    def _save(self, kind):
        filt = "PNG (*.png)" if kind == "png" else "PDF (*.pdf)"
        ext = "." + kind
        folder = os.path.expanduser("~")
        try:
            from .project import project_folder
            pf = project_folder()
            if pf:
                folder = pf
        except Exception:  # noqa: BLE001
            pass
        default_path = os.path.join(folder, "elevation_profile" + ext)
        path, _ = QFileDialog.getSaveFileName(self, tr("Save Elevation Profile Chart"), default_path, filt)
        if not path:
            return
        if not path.lower().endswith(ext):
            path += ext
        try:
            if kind == "pdf":
                save_profile_pdf(path, self.series_list, title=self.title_edit.text())
            else:
                save_profile_png(path, self.series_list, title=self.title_edit.text())
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        if self.plugin is not None and hasattr(self.plugin, "iface"):
            self.plugin.iface.messageBar().pushSuccess(APP_NAME, bar_text(tr("Saved: {p}").format(p=path)))


def open_for_layer(plugin, layer=None):
    """The chart of the active layer, when it holds the points made by Elevation Profile."""
    from qgis.core import NULL, Qgis, QgsFeatureRequest, QgsVectorLayer

    layer = layer or plugin.iface.activeLayer()
    need = ("line_id", "distance", "elevation")
    if not isinstance(layer, QgsVectorLayer) or any(layer.fields().indexOf(n) < 0 for n in need):
        plugin.iface.messageBar().pushMessage(
            APP_NAME, tr("Select the profile points layer made by Elevation Profile, then open the chart."),
            Qgis.MessageLevel.Info, 8)
        return None
    req = QgsFeatureRequest().setFlags(Qgis.FeatureRequestFlag.NoGeometry)
    req.setSubsetOfAttributes(list(need), layer.fields())
    rows = [(f["line_id"], float(f["distance"]), None if f["elevation"] in (None, NULL) else float(f["elevation"]))
            for f in layer.getFeatures(req) if f["distance"] not in (None, NULL)]
    if not any(r[2] is not None for r in rows):
        plugin.iface.messageBar().pushMessage(
            APP_NAME, tr("No valid elevation values were found along the lines to plot."),
            Qgis.MessageLevel.Warning, 8)
        return None
    rows.sort(key=lambda r: (r[0], r[1]))
    dlg = ProfileChartDialog(rows, title=layer.name(), plugin=plugin)
    dlg.exec()
    return dlg
