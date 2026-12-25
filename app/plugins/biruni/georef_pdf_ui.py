"""Interactive Georeference PDF / image panel: reuses Place Image's live see-through click tool to pick
control points directly on the page and the map, supports similarity, affine and projective transforms,
shows a live residual table with RMS and outlier highlighting, and writes the GeoTIFF in a QgsTask."""
import os

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsRasterLayer, QgsTask,
                       QgsUnitTypes)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QBrush, QColor
from qgis.PyQt.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
                                 QHeaderView, QLabel, QMessageBox, QProgressBar, QPushButton, QSlider,
                                 QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import quick_align as qa
from .algorithms import georef_pdf as gp
from .algorithms.scan_to_parcels import PlanTransform, kind_label
from .i18n import tr
from .theme import TOKENS
from .version import APP_NAME
from .widgets import card, hint, panel_qss, rtl_labels, title
from .safe_text import bar_text

TRANSFORM_OPTIONS = [
    ("auto", "Automatic (from the number of points)"),
    ("similarity", "Scale and rotation (2+ points)"),
    ("affine", "Affine (3+ points)"),
    ("projective", "Projective (4+ points)"),
]


class _GeorefTask(QgsTask):
    """Write the affine/projective georeferenced GeoTIFF off the UI thread (no engine Qt objects in closures)."""

    def __init__(self, image_path, page, dpi, pairs, kind, crs_wkt, dest, on_done):
        super().__init__(tr("Georeferencing PDF / image"), QgsTask.Flag.CanCancel)
        self.image_path = image_path
        self.page = page
        self.dpi = dpi
        self.pairs = list(pairs)
        self.kind = kind
        self.crs_wkt = crs_wkt
        self.dest = dest
        self.on_done = on_done
        self.fit = None
        self.error = None

    def run(self):
        try:
            self.setProgress(15)
            if self.isCanceled():
                return False
            crs = QgsCoordinateReferenceSystem()
            if self.crs_wkt:
                crs.createFromWkt(self.crs_wkt)
            self.fit = gp.georef_file(self.image_path, self.page, self.dpi, self.pairs, self.kind, crs, self.dest)
            self.setProgress(100)
            return not self.isCanceled()
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return False

    def finished(self, ok):
        self.on_done(ok, self.fit, self.error, self.isCanceled())


class GeorefPdfPanel(QDialog):
    """Floating Biruni panel for clicking control points on a PDF page, picking affine/projective,
    inspecting per-point residuals, and saving a GeoTIFF."""

    def __init__(self, aligner, plugin=None, parent=None):
        super().__init__(parent or (plugin.iface.mainWindow() if plugin and hasattr(plugin, "iface") else None))
        self.aligner = aligner
        self.plugin = plugin
        self._task = None
        self._fit = None
        self.saved_path = None
        aligner.panel = self

        self.setObjectName("BiruniGeorefPdf")
        self.setWindowTitle(tr("Georeference PDF / Image"))
        self.setModal(False)
        self.resize(620, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        root.addWidget(title(tr("Georeference PDF / Image")))
        root.addWidget(hint(tr("Click a point on the PDF page, then click the matching place on the map. "
                               "Uncheck 'Pick points' to drag/rotate/resize the page roughly into position.")))

        # Controls card
        _c1, lay1 = card(root)
        form = QFormLayout()
        form.setHorizontalSpacing(10)

        self.op_slider = QSlider(Qt.Orientation.Horizontal)
        self.op_slider.setRange(10, 100)
        self.op_slider.setValue(int(aligner.opacity * 100))
        self.op_slider.valueChanged.connect(lambda n: aligner.set_opacity(n / 100.0))
        form.addRow(tr("See-through"), self.op_slider)

        self.transform_combo = QComboBox()
        for key, label in TRANSFORM_OPTIONS:
            self.transform_combo.addItem(tr(label), key)
        self.transform_combo.setCurrentIndex(2)  # Affine by default for PDF georeferencing
        self.transform_combo.currentIndexChanged.connect(lambda *_: self._recompute())
        form.addRow(tr("Transformation"), self.transform_combo)
        lay1.addLayout(form)

        mode_row = QHBoxLayout()
        self.two_point = QPushButton(tr("Pick control points"))
        self.two_point.setCheckable(True)
        self.two_point.setChecked(True)
        self.two_point.toggled.connect(lambda on: aligner.tool.set_two_point(on, reset=False))
        fit_btn = QPushButton(tr("Fit to the view"))
        fit_btn.clicked.connect(self._fit_view)
        mode_row.addWidget(self.two_point)
        mode_row.addWidget(fit_btn)
        mode_row.addStretch(1)
        lay1.addLayout(mode_row)

        # Residual table
        self.table = QTableWidget(0, 6)
        self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalHeaderLabels([
            "#", tr("Pixel X"), tr("Pixel Y"), tr("Map X"), tr("Map Y"), tr("Residual")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for col in range(1, 6):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

        tbl_row = QHBoxLayout()
        self.remove_btn = QPushButton(tr("Remove selected point"))
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_btn = QPushButton(tr("Clear all"))
        self.clear_btn.clicked.connect(self._clear_all)
        tbl_row.addWidget(self.remove_btn)
        tbl_row.addWidget(self.clear_btn)
        tbl_row.addStretch(1)
        root.addLayout(tbl_row)

        self.status_label = QLabel()
        self.status_label.setObjectName("Value")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        btns = QHBoxLayout()
        self.save_btn = QPushButton(tr("Georeference & Save GeoTIFF…"))
        self.save_btn.setObjectName("Primary")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save)
        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.clicked.connect(self._cancel_or_close)
        btns.addStretch(1)
        btns.addWidget(self.save_btn)
        btns.addWidget(self.cancel_btn)
        root.addLayout(btns)

        # Start immediately in point-picking mode
        aligner.tool.set_two_point(True, reset=False)
        self.refresh_theme()
        self._recompute()

    def _is_dark(self):
        if self.plugin is not None and hasattr(self.plugin, "theme"):
            return self.plugin.theme.is_dark()
        return self.palette().window().color().lightness() < 128

    def _tokens(self):
        if self.plugin is not None and hasattr(self.plugin, "theme"):
            return self.plugin.theme.tokens()
        return TOKENS["dark" if self._is_dark() else "light"]

    def refresh_theme(self):
        self.setStyleSheet(panel_qss(self._tokens(), "BiruniGeorefPdf"))
        rtl_labels(self)

    def sync(self):
        pass

    def show_pairs(self, pairs, pending):
        self._recompute(pairs=pairs, pending=pending)

    def _units(self):
        u = QgsUnitTypes.toAbbreviatedString(self.aligner.crs.mapUnits()) or "u"
        return tr("m") if u == "m" else u

    def _recompute(self, pairs=None, pending=None):
        pairs = self.aligner.tool.pairs if pairs is None else pairs
        pending = self.aligner.tool.pending if pending is None else pending
        kind = self.transform_combo.currentData() or "auto"
        units = self._units()
        tok = self._tokens()

        fit = None
        fit_err = ""
        need = PlanTransform.MIN_POINTS.get(kind, 2)
        if len(pairs) >= need:
            try:
                fit = gp.fit_control_points(
                    pairs, kind=kind, width=self.aligner.placement.width, height=self.aligner.placement.height)
            except ValueError as e:
                fit_err = str(e)
        self._fit = fit

        self.table.setRowCount(len(pairs))
        for i, ((px, py), (mx, my)) in enumerate(pairs):
            res_text = "—"
            is_outlier = False
            if fit is not None and i < len(fit["rows"]):
                row_info = fit["rows"][i]
                res_text = f"{row_info['residual']:.3f} {units}"
                is_outlier = row_info["outlier"]
            vals = [str(i + 1), f"{px:.1f}", f"{py:.1f}", f"{mx:.3f}", f"{my:.3f}", res_text]
            for c, txt in enumerate(vals):
                it = QTableWidgetItem(txt)
                if c in (0, 5):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if is_outlier:
                    it.setBackground(QBrush(QColor(tok["warning_soft"])))
                    it.setForeground(QBrush(QColor(tok["warning"])))
                self.table.setItem(i, c, it)

        self.remove_btn.setEnabled(len(pairs) > 0)
        self.clear_btn.setEnabled(len(pairs) > 0)
        self.save_btn.setEnabled(fit is not None)

        parts = []
        if fit is not None:
            parts.append(tr("{n} points · {k} · RMS: {r:.3f} {u}").format(
                n=len(pairs), k=kind_label(fit["kind"]), r=fit["rms"], u=units))
            if any(r["outlier"] for r in fit["rows"]):
                parts.append(tr("Highlighted point(s) exceed 5 pixels: check or remove them."))
        elif fit_err == "collinear":
            parts.append(tr("The control points are on one line: add points spread over the page."))
        else:
            parts.append(tr("At least {n} control points are needed ({m} picked).").format(n=need, m=len(pairs)))
        if pending is not None:
            parts.append(tr("Now click the matching place on the map."))
        self.status_label.setText("  ·  ".join(parts))

    def _fit_view(self):
        ext = self.aligner.canvas.extent()
        pl = self.aligner.placement
        self.aligner.set_placement(qa.Placement.fit_extent(
            pl.width, pl.height, ext.xMinimum(), ext.yMinimum(), ext.xMaximum(), ext.yMaximum()))

    def _remove_selected(self):
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            if self.aligner.tool.pairs:
                self.aligner.tool.remove_pair(len(self.aligner.tool.pairs) - 1)
            return
        for r in rows:
            self.aligner.tool.remove_pair(r)

    def _clear_all(self):
        self.aligner.tool.clear_pairs()

    def _default_output(self):
        folder = os.path.dirname(self.aligner.image_path)
        try:
            from .project import project_folder
            pf = project_folder()
            if pf:
                folder = os.path.join(pf, "data")
                os.makedirs(folder, exist_ok=True)
        except Exception:  # noqa: BLE001
            pass
        return os.path.join(folder, f"{self.aligner.name}_georef.tif")

    def _save(self):
        if self._fit is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save Georeferenced GeoTIFF"), self._default_output(), "GeoTIFF (*.tif)")
        if not path:
            return
        if not path.lower().endswith((".tif", ".tiff")):
            path += ".tif"
        self.save_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        kind = self.transform_combo.currentData() or "auto"
        self._task = _GeorefTask(
            self.aligner.image_path, self.aligner.page, self.aligner.dpi,
            self.aligner.tool.pairs, kind, self.aligner.crs.toWkt(), path,
            self._on_finished,
        )
        self._task.progressChanged.connect(lambda p: self.progress.setValue(int(p)))
        QgsApplication.taskManager().addTask(self._task)

    def _on_finished(self, ok, fit, error, cancelled):
        dest = self._task.dest if self._task is not None else ""
        self._task = None
        self.progress.setVisible(False)
        self.save_btn.setEnabled(self._fit is not None)
        if cancelled:
            self.status_label.setText(tr("Cancelled."))
            return
        if not ok or error:
            QMessageBox.warning(self, APP_NAME, error or tr("The georeferenced image could not be written."))
            return
        self.saved_path = dest
        self.aligner.close()
        lyr = QgsRasterLayer(dest, os.path.splitext(os.path.basename(dest))[0], "gdal")
        if lyr.isValid():
            QgsProject.instance().addMapLayer(lyr)
        if self.plugin is not None and hasattr(self.plugin, "iface"):
            self.plugin.iface.messageBar().pushSuccess(
                APP_NAME, bar_text(tr("Georeferenced «{f}» ({k}, RMS {r:.3f}).").format(
                    f=os.path.basename(dest), k=kind_label(fit["kind"]), r=fit["rms"])))

    def _cancel_or_close(self):
        if self._task is not None:
            self._task.cancel()
            return
        self.aligner.close()

    def _leave(self):
        if self.aligner.panel is self:
            if self._task is not None:
                self._task.cancel()     # it reads the files that are removed now
            self.aligner.panel = None
            self.aligner.close()

    def reject(self):   # Escape only hides a dialog: placing mode and its temporary layer would stay
        if self._task is not None and self.aligner.panel is self:
            self._task.cancel()         # Escape while it writes: stop the writing first
            return
        self._leave()
        super().reject()

    def closeEvent(self, e):  # noqa: N802
        self._leave()
        super().closeEvent(e)


def start(plugin, path=None, page=None, dpi=200):
    """Pick a PDF or image, lay it see-through on the map, and open the click-to-georeference panel."""
    iface = plugin.iface
    if not path:
        path, _ = QFileDialog.getOpenFileName(
            iface.mainWindow(), tr("Choose a PDF or image to georeference"), "",
            tr("Images and PDF") + " (*.pdf *.tif *.tiff *.png *.jpg *.jpeg *.bmp *.gif)")
        if not path:
            return None
    if page is None:
        page = qa.ask_page(iface.mainWindow(), path) if path.lower().endswith(".pdf") else 1
        if page is None:
            return None
    previous = getattr(plugin, "_quick_align", None)
    if previous is not None:
        try:
            previous.close()
        except Exception:  # noqa: BLE001
            pass
        plugin._quick_align = None
    try:
        aligner = qa.QuickAligner(
            iface, path, page, getattr(getattr(plugin, "project", None), "_offered", None), dpi=dpi)
    except Exception as e:  # noqa: BLE001
        QMessageBox.warning(iface.mainWindow(), APP_NAME, tr("The image could not be opened: {e}").format(e=e))
        return None
    panel = GeorefPdfPanel(aligner, plugin=plugin, parent=iface.mainWindow())
    panel.show()
    plugin._quick_align = aligner
    return aligner
