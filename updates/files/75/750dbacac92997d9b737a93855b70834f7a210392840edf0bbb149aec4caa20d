"""Interactive dialog for contours, slope and hillshade from any DEM layer (or right after a DEM download),
with optional area clipping to a chosen boundary polygon layer and background QgsTask execution."""
import os
import shutil
import tempfile

from qgis.core import (Qgis, QgsApplication, QgsProject, QgsRasterLayer, QgsTask, QgsVectorLayer)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
                                 QHBoxLayout, QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton,
                                 QSpinBox, QVBoxLayout)

from .algorithms import dem_derivatives as drv
from .free_names import free_path
from .i18n import tr
from .theme import TOKENS
from .version import APP_NAME
from .widgets import card, hint, panel_qss, rtl_labels, title
from .safe_text import bar_text


class _DemTask(QgsTask):
    """Runs clipping, contours, slope and hillshade off the UI thread (no engine Qt objects in closures)."""

    def __init__(self, spec, on_done):
        super().__init__(tr("Contours and slope from elevation"), QgsTask.Flag.CanCancel)
        self.spec = spec
        self.on_done = on_done
        self.error = None
        self.outputs = {}

    def run(self):
        s = self.spec
        work = tempfile.mkdtemp(prefix="biruni_dem_task_")
        try:
            active_dem = s["dem_path"]
            if s.get("cutline_path"):
                # Clip using the pre-exported cutline GeoPackage so no QgsVectorLayer is touched off-thread
                from osgeo import gdal

                with gdal.ExceptionMgr(useExceptions=True):
                    clip_out = s.get("clipped_out") or os.path.join(work, "clipped.tif")
                    opts = gdal.WarpOptions(
                        format="GTiff",
                        cutlineDSName=s["cutline_path"],
                        cutlineLayer="boundary",
                        cropToCutline=True,
                        dstNodata=s["nodata"],
                        creationOptions=["COMPRESS=DEFLATE", "TILED=YES"],
                        callback=lambda p, _m, _d: 0 if self.isCanceled() else (self.setProgress(p * 30.0) or 1),
                    )
                    ds = gdal.Warp(clip_out, active_dem, options=opts)
                    if self.isCanceled():
                        return False
                    if ds is None:
                        raise RuntimeError(tr("Could not clip the elevation raster to the boundary."))
                    ds = None
                    _lo, _hi, valid = drv.raster_minmax(clip_out)
                    if valid == 0:
                        raise RuntimeError(tr("No valid elevation cells were found inside the boundary polygon."))
                    active_dem = clip_out
                    if s.get("clipped_out"):
                        self.outputs["clipped"] = clip_out

            if self.isCanceled():
                return False
            if s.get("contours_out"):
                self.outputs["contours"] = drv.make_contours(
                    active_dem, s["contours_out"], interval=s["interval"], index_every=s["index_every"],
                    feedback=self)
                if self.isCanceled() or self.outputs["contours"] is None:
                    return False

            if s.get("slope_out"):
                self.outputs["slope"] = drv.make_slope(
                    active_dem, s["slope_out"], units=s["slope_units"], feedback=self)
                if self.isCanceled() or self.outputs["slope"] is None:
                    return False

            if s.get("hillshade_out"):
                self.outputs["hillshade"] = drv.make_hillshade(active_dem, s["hillshade_out"], feedback=self)
                if self.isCanceled() or self.outputs["hillshade"] is None:
                    return False

            self.setProgress(100.0)
            return True
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return False
        finally:
            shutil.rmtree(work, ignore_errors=True)
            if s.get("cutline_dir"):
                shutil.rmtree(s["cutline_dir"], ignore_errors=True)

    def finished(self, ok):
        self.on_done(ok, self.outputs, self.error, self.isCanceled())


class DemDerivativesDialog(QDialog):
    """Choose a DEM, optional boundary polygon, contours & slope options, and run in the background."""

    def __init__(self, plugin=None, dem_layer=None, parent=None):
        super().__init__(parent or (plugin.iface.mainWindow() if plugin and hasattr(plugin, "iface") else None))
        self.plugin = plugin
        self._task = None
        self._closed = False
        self.setObjectName("BiruniDemDerivatives")
        self.setWindowTitle(tr("Contours and Slope from Elevation (DEM)"))
        self.resize(560, 490)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        root.addWidget(title(tr("Contours and Slope from Elevation (DEM)")))
        root.addWidget(hint(tr("Generate styled contour lines and a slope raster from any elevation layer, "
                               "optionally clipped to a boundary polygon.")))

        # Source & boundary card
        _c1, lay1 = card(root)
        f1 = QFormLayout()
        f1.setHorizontalSpacing(12)
        self.dem_combo = QComboBox()
        self._populate_dems(dem_layer)
        self.dem_combo.currentIndexChanged.connect(self._sync_output_dir)
        f1.addRow(tr("Elevation (DEM)"), self.dem_combo)

        self.boundary_combo = QComboBox()
        self._populate_boundaries()
        self.boundary_combo.currentIndexChanged.connect(self._sync_boundary_state)
        f1.addRow(tr("Boundary polygon"), self.boundary_combo)

        self.selected_only = QCheckBox(tr("Use selected boundary features only"))
        self.selected_only.setEnabled(False)
        f1.addRow("", self.selected_only)
        lay1.addLayout(f1)

        # Options card
        _c2, lay2 = card(root)
        self.chk_contours = QCheckBox(tr("Generate contour lines"))
        self.chk_contours.setChecked(True)
        self.chk_contours.toggled.connect(self._sync_options)
        lay2.addWidget(self.chk_contours)

        f2 = QFormLayout()
        f2.setHorizontalSpacing(12)
        self.interval_spin = QDoubleSpinBox()
        self.interval_spin.setRange(0.0, 10000.0)
        self.interval_spin.setDecimals(2)
        self.interval_spin.setSpecialValueText(tr("Automatic"))
        self.interval_spin.setSuffix(" " + tr("m"))
        f2.addRow(tr("Contour interval"), self.interval_spin)

        self.index_spin = QSpinBox()
        self.index_spin.setRange(1, 20)
        self.index_spin.setValue(5)
        f2.addRow(tr("Index contour every"), self.index_spin)
        lay2.addLayout(f2)

        self.chk_slope = QCheckBox(tr("Generate slope raster"))
        self.chk_slope.setChecked(True)
        self.chk_slope.toggled.connect(self._sync_options)
        lay2.addWidget(self.chk_slope)

        f3 = QFormLayout()
        f3.setHorizontalSpacing(12)
        self.slope_units = QComboBox()
        for label, key in zip(drv.SLOPE_UNITS, drv.SLOPE_UNIT_KEYS):
            self.slope_units.addItem(tr(label), key)
        f3.addRow(tr("Slope units"), self.slope_units)
        lay2.addLayout(f3)

        self.chk_hillshade = QCheckBox(tr("Also make a hillshade"))
        self.chk_hillshade.setChecked(False)
        lay2.addWidget(self.chk_hillshade)

        # Output folder
        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        self.out_dir = QLineEdit()
        self.out_dir.setPlaceholderText(tr("Output folder…"))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse_dir)
        out_row.addWidget(QLabel(tr("Output folder")))
        out_row.addWidget(self.out_dir, 1)
        out_row.addWidget(browse)
        root.addLayout(out_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        self.status_label = hint("")
        root.addWidget(self.status_label)

        btns = QHBoxLayout()
        self.run_btn = QPushButton(tr("Run"))
        self.run_btn.setObjectName("Primary")
        self.run_btn.clicked.connect(self._start)
        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.clicked.connect(self._cancel_or_close)
        btns.addStretch(1)
        btns.addWidget(self.run_btn)
        btns.addWidget(self.cancel_btn)
        root.addLayout(btns)

        self._sync_output_dir()
        self._sync_boundary_state()
        self._sync_options()
        self.refresh_theme()

    def _populate_dems(self, preferred=None):
        self.dem_combo.clear()
        pref_id = preferred.id() if isinstance(preferred, QgsRasterLayer) else None
        chosen = 0
        for lyr in QgsProject.instance().mapLayers().values():
            if isinstance(lyr, QgsRasterLayer) and lyr.providerType() == "gdal" and os.path.exists(lyr.source()):
                if lyr.id() == pref_id:
                    chosen = self.dem_combo.count()
                self.dem_combo.addItem(lyr.name(), lyr.id())
        if self.dem_combo.count() > 0:
            self.dem_combo.setCurrentIndex(chosen)

    def _populate_boundaries(self):
        self.boundary_combo.clear()
        self.boundary_combo.addItem(tr("Full elevation extent (no clip)"), "")
        for lyr in QgsProject.instance().mapLayers().values():
            if isinstance(lyr, QgsVectorLayer) and lyr.geometryType() == Qgis.GeometryType.Polygon:
                self.boundary_combo.addItem(lyr.name(), lyr.id())

    def _default_output_folder(self):
        try:
            from .project import project_folder
            pf = project_folder()
            if pf:
                d = os.path.join(pf, "data")
                os.makedirs(d, exist_ok=True)
                return d
        except Exception:  # noqa: BLE001
            pass
        lid = self.dem_combo.currentData()
        lyr = QgsProject.instance().mapLayer(lid) if lid else None
        if lyr is not None and os.path.exists(lyr.source()):
            return os.path.dirname(lyr.source())
        return os.path.expanduser("~")

    def _sync_output_dir(self):
        if not self.out_dir.text().strip():
            self.out_dir.setText(self._default_output_folder())

    def _sync_boundary_state(self):
        bid = self.boundary_combo.currentData()
        lyr = QgsProject.instance().mapLayer(bid) if bid else None
        has_sel = bool(lyr and lyr.selectedFeatureCount() > 0)
        self.selected_only.setEnabled(bool(lyr))
        self.selected_only.setChecked(has_sel)

    def _sync_options(self):
        c_on = self.chk_contours.isChecked()
        self.interval_spin.setEnabled(c_on)
        self.index_spin.setEnabled(c_on)
        self.slope_units.setEnabled(self.chk_slope.isChecked())

    def _browse_dir(self):
        folder = QFileDialog.getExistingDirectory(self, tr("Output folder"), self.out_dir.text() or os.path.expanduser("~"))
        if folder:
            self.out_dir.setText(folder)

    def _is_dark(self):
        if self.plugin is not None and hasattr(self.plugin, "theme"):
            return self.plugin.theme.is_dark()
        return self.palette().window().color().lightness() < 128

    def refresh_theme(self):
        dark = self._is_dark()
        tok = self.plugin.theme.tokens() if (self.plugin is not None and hasattr(self.plugin, "theme")) \
            else TOKENS["dark" if dark else "light"]
        self.setStyleSheet(panel_qss(tok, "BiruniDemDerivatives"))
        rtl_labels(self)

    def _prepare_cutline(self, boundary_layer, dem_path):
        """Export the boundary layer (reprojected to DEM CRS) on the UI thread before launching the task."""
        from osgeo import gdal, ogr, osr
        from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsRectangle

        sel_only = self.selected_only.isChecked()
        feats = boundary_layer.selectedFeatures() if sel_only else list(boundary_layer.getFeatures())
        if not feats:
            raise ValueError(tr("The boundary layer has no features."))
        with gdal.ExceptionMgr(useExceptions=True):
            ds = gdal.Open(dem_path)
            gt = ds.GetGeoTransform()
            wkt = ds.GetProjection()
            nodata = ds.GetRasterBand(1).GetNoDataValue()
            if nodata is None:
                nodata = -9999.0
            rx0 = min(gt[0], gt[0] + gt[1] * ds.RasterXSize)
            rx1 = max(gt[0], gt[0] + gt[1] * ds.RasterXSize)
            ry0 = min(gt[3], gt[3] + gt[5] * ds.RasterYSize)
            ry1 = max(gt[3], gt[3] + gt[5] * ds.RasterYSize)
            dem_rect = QgsRectangle(rx0, ry0, rx1, ry1)
            ds = None
            dem_crs = QgsCoordinateReferenceSystem()
            if wkt:
                dem_crs.createFromWkt(wkt)
            xform = (QgsCoordinateTransform(boundary_layer.crs(), dem_crs, QgsProject.instance().transformContext())
                     if (dem_crs.isValid() and boundary_layer.crs().isValid()) else None)
            cut_dir = tempfile.mkdtemp(prefix="biruni_cut_")
            cut_path = os.path.join(cut_dir, "cutline.gpkg")
            srs = osr.SpatialReference()
            if wkt:
                srs.ImportFromWkt(wkt)
            cds = ogr.GetDriverByName("GPKG").CreateDataSource(cut_path)
            clyr = cds.CreateLayer("boundary", srs if wkt else None, ogr.wkbMultiPolygon)
            union_rect = QgsRectangle()
            kept = 0
            for f in feats:
                g = QgsGeometry(f.geometry())
                if g.isEmpty():
                    continue
                if xform is not None:
                    g.transform(xform)
                union_rect.combineExtentWith(g.boundingBox())
                of = ogr.Feature(clyr.GetLayerDefn())
                of.SetGeometry(ogr.CreateGeometryFromWkb(bytes(g.asWkb())))
                clyr.CreateFeature(of)
                kept += 1
            cds = None
            if kept == 0 or not union_rect.intersects(dem_rect):
                shutil.rmtree(cut_dir, ignore_errors=True)
                raise ValueError(tr("The boundary polygon does not overlap the elevation raster."))
            return cut_dir, cut_path, nodata

    def _start(self):
        lid = self.dem_combo.currentData()
        dem_layer = QgsProject.instance().mapLayer(lid) if lid else None
        if dem_layer is None:
            QMessageBox.warning(self, APP_NAME, tr("Choose an elevation (DEM) layer first."))
            return
        if not (self.chk_contours.isChecked() or self.chk_slope.isChecked() or self.chk_hillshade.isChecked()):
            QMessageBox.warning(self, APP_NAME, tr("Choose at least one output: contours, slope or hillshade."))
            return
        folder = self.out_dir.text().strip() or self._default_output_folder()
        os.makedirs(folder, exist_ok=True)
        stem = os.path.splitext(os.path.basename(dem_layer.source()))[0] or "dem"

        cut_dir = cut_path = None
        nodata = -9999.0
        bid = self.boundary_combo.currentData()
        if bid:
            blyr = QgsProject.instance().mapLayer(bid)
            if blyr is None:    # removed while the window was open: clipping must not be skipped in silence
                QMessageBox.warning(self, APP_NAME, tr("The boundary layer is no longer in the map. Choose it again."))
                return
            else:
                try:
                    cut_dir, cut_path, nodata = self._prepare_cutline(blyr, dem_layer.source())
                except Exception as e:  # noqa: BLE001
                    QMessageBox.warning(self, APP_NAME, str(e))
                    return

        spec = {
            "dem_path": dem_layer.source(),
            "cutline_dir": cut_dir,
            "cutline_path": cut_path,
            "nodata": nodata,
            "clipped_out": free_path(os.path.join(folder, f"{stem}_clipped.tif")) if cut_path else "",
            "contours_out": free_path(os.path.join(folder, f"{stem}_contours.gpkg")) if self.chk_contours.isChecked() else "",
            "interval": self.interval_spin.value(),
            "index_every": self.index_spin.value(),
            "slope_out": free_path(os.path.join(folder, f"{stem}_slope.tif")) if self.chk_slope.isChecked() else "",
            "slope_units": self.slope_units.currentData() or "degree",
            "hillshade_out": free_path(os.path.join(folder, f"{stem}_hillshade.tif")) if self.chk_hillshade.isChecked() else "",
        }
        self.run_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status_label.setText(tr("Working…"))

        self._task = _DemTask(spec, self._on_finished)
        self._task.progressChanged.connect(lambda p: self.progress.setValue(int(p)))
        QgsApplication.taskManager().addTask(self._task)

    def _on_finished(self, ok, outputs, error, cancelled):
        self._task = None
        if self._closed:    # the window was closed: the job was stopped, nothing is added
            return
        self.run_btn.setEnabled(True)
        self.progress.setVisible(False)
        if cancelled:
            self.status_label.setText(tr("Cancelled."))
            return
        if not ok or error:
            self.status_label.setText(error or tr("Failed."))
            QMessageBox.warning(self, APP_NAME, error or tr("Could not build the elevation outputs."))
            return
        proj = QgsProject.instance()
        added = []
        if outputs.get("hillshade"):
            lyr = QgsRasterLayer(outputs["hillshade"], tr("Hillshade"), "gdal")
            if lyr.isValid():
                proj.addMapLayer(lyr)
                added.append(lyr.name())
        if outputs.get("slope"):
            lyr = QgsRasterLayer(outputs["slope"]["path"], tr("Slope"), "gdal")
            if lyr.isValid():
                proj.addMapLayer(lyr)
                added.append(lyr.name())
        if outputs.get("contours"):
            c = outputs["contours"]
            lyr = QgsVectorLayer(c["path"], tr("Contours ({i:g} m)").format(i=c["interval"]), "ogr")
            if lyr.isValid():
                proj.addMapLayer(lyr)
                added.append(lyr.name())
        msg = tr("Added: {layers}").format(layers=", ".join(added))
        self.status_label.setText(msg)
        notes = (outputs.get("slope") or {}).get("notes") or []
        if notes:       # what had to be assumed about the units: the figures depend on it
            QMessageBox.information(self, APP_NAME, "\n\n".join(notes))
        if self.plugin is not None and hasattr(self.plugin, "iface"):
            self.plugin.iface.messageBar().pushSuccess(APP_NAME, bar_text(msg))
        self.accept()

    def reject(self):
        self._closed = True
        if self._task is not None:
            self._task.cancel()
        super().reject()

    def _cancel_or_close(self):
        if self._task is not None:
            self._task.cancel()
            self.status_label.setText(tr("Cancelling…"))
            return
        self.reject()


_open = None    # the window on screen: it does not block the map, so something has to hold it


def open_dialog(plugin, dem_layer=None):
    """Open the Contours & Slope dialog for any DEM layer (or right after a DEM download)."""
    global _open
    if _open is not None and not sip.isdeleted(_open) and _open.isVisible():
        if _open._task is not None:     # working: show it, do not stop it
            _open.raise_()
            return _open
        _open.close()
    dlg = DemDerivativesDialog(plugin=plugin, dem_layer=dem_layer)
    if dlg.dem_combo.count() == 0:
        if plugin is not None and hasattr(plugin, "iface"):
            plugin.iface.messageBar().pushMessage(
                APP_NAME, tr("Add an elevation raster (DEM) to the map first."), Qgis.MessageLevel.Warning, 8)
        return None
    _open = dlg
    dlg.show()
    return dlg
