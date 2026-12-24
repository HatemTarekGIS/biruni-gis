"""Interactive dialog for importing survey field-book files (Leica GSI, Trimble JobXML, Topcon GTS-7,
Sokkia SDR33, and plain CSV/TXT with a live column picker) and inspecting skipped lines."""
import os

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsFields,
                       QgsGeometry, QgsPoint, QgsProject, QgsProviderRegistry, QgsSettings, QgsTask,
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.gui import QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import QMetaType, Qt
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
                                 QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar,
                                 QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from .. import free_names, safe_files
from ..i18n import tr
from ..theme import TOKENS
from ..version import APP_NAME
from ..widgets import card, hint, panel_qss, rtl_labels, title
from . import fieldbook as fb

DIR_KEY = "biruni/fieldbook_dir"
DELIM_CHOICES = [("", "Automatic"), (",", "Comma (,)"), (";", "Semicolon (;)"), ("\t", "Tab"), (" ", "Space")]


class _ExportFieldbookTask(QgsTask):
    """Write parsed survey points to a GeoPackage off the UI thread."""

    def __init__(self, points, crs_wkt, out_path, layer_name, on_done):
        super().__init__(tr("Saving survey points"), QgsTask.Flag.CanCancel)
        self.points = points
        self.crs_wkt = crs_wkt
        self.out_path = out_path
        self.layer_name = layer_name
        self.on_done = on_done
        self.error = None

    def run(self):
        try:
            fields = QgsFields()
            for name, typ in (
                ("point_id", QMetaType.Type.QString),
                ("easting", QMetaType.Type.Double),
                ("northing", QMetaType.Type.Double),
                ("elevation", QMetaType.Type.Double),
                ("code", QMetaType.Type.QString),
                ("description", QMetaType.Type.QString),
                ("source", QMetaType.Type.QString),
                ("line_no", QMetaType.Type.Int),
            ):
                fields.append(QgsField(name, typ))
            # 3D only when every point has a height: none is ever made up as 0
            has_z = all(p.elevation is not None for p in self.points)
            wkb = Qgis.WkbType.PointZ if has_z else Qgis.WkbType.Point
            crs = QgsCoordinateReferenceSystem()
            if self.crs_wkt:
                crs.createFromWkt(self.crs_wkt)
            opts = QgsVectorFileWriter.SaveVectorOptions()
            opts.driverName = "GPKG"
            opts.layerName = self.layer_name
            opts.fileEncoding = "UTF-8"
            existed = os.path.exists(self.out_path)
            opts.actionOnExistingFile = (QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                                         if existed
                                         else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile)
            writer = QgsVectorFileWriter.create(self.out_path, fields, wkb, crs,
                                                QgsProject.instance().transformContext(), opts)
            if writer is None or writer.hasError():
                raise RuntimeError(writer.errorMessage() if writer else self.out_path)
            total = max(len(self.points), 1)
            failed = 0
            for i, pt in enumerate(self.points):
                if i % 500 == 0:
                    if self.isCanceled():
                        break
                    self.setProgress(100.0 * i / total)
                f = QgsFeature(fields)
                geom = (QgsGeometry(QgsPoint(pt.easting, pt.northing, pt.elevation))
                        if has_z else QgsGeometry(QgsPoint(pt.easting, pt.northing)))
                f.setGeometry(geom)
                f.setAttributes([pt.point_id, pt.easting, pt.northing, pt.elevation, pt.code, pt.description,
                                 pt.source_type, pt.line_no])
                if not writer.addFeature(f):
                    failed += 1
            flushed = writer.flushBuffer()
            broken = writer.hasError() != QgsVectorFileWriter.WriterError.NoError
            message = writer.errorMessage()
            del writer
            if self.isCanceled():
                self._discard(existed)
                return False
            if failed or broken or not flushed:
                self.error = tr("{n} points could not be written. Nothing was kept. Check the disk space and that "
                                "the file is not open in another program, then import again.").format(
                    n=failed or len(self.points))
                if message:
                    self.error += "\n" + message
                self._discard(existed)
                return False
            self.setProgress(100.0)
            return True
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return False

    def _discard(self, existed):
        """Take the half-written table away again: a new file whole, else only the table this run added."""
        try:
            if existed:
                connection = QgsProviderRegistry.instance().providerMetadata("ogr").createConnection(
                    self.out_path, {})
                connection.dropVectorTable("", self.layer_name)
            else:
                os.remove(self.out_path)
        except Exception as e:  # noqa: BLE001
            self.error = tr("The unfinished layer {name} could not be removed from {file}: do not use it.").format(
                name=self.layer_name, file=self.out_path) + "\n" + str(e)

    def finished(self, ok):
        self.on_done(ok, self.error, self.isCanceled())


class FieldbookDialog(QDialog):
    """Import survey field books (GSI, JobXML, GTS-7, SDR33) and CSV/TXT with a live column picker."""

    def __init__(self, plugin=None, path=None, parent=None):
        super().__init__(parent or (plugin.iface.mainWindow() if plugin and hasattr(plugin, "iface") else None))
        self.plugin = plugin
        self._result = None
        self._csv_headers = []
        self._busy = False
        self._task = None
        self.saved_path = None
        self.setObjectName("BiruniFieldbook")
        self.setWindowTitle(tr("Import Survey Field Book"))
        self.resize(840, 660)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        root.addWidget(title(tr("Import Survey Field Book")))
        root.addWidget(hint(tr("Reads Leica GSI (8 / 16), Trimble JobXML, Topcon GTS-7, Sokkia SDR33, or plain "
                               "CSV / TXT with a column picker. Unrecognised lines are counted and listed.")))

        # File and format row
        top = QHBoxLayout()
        top.setSpacing(6)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(tr("Survey file (.gsi, .jxl, .gt7, .sdr, .csv, .txt)…"))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse)
        self.fmt_combo = QComboBox()
        for key, label in fb.FORMATS:
            self.fmt_combo.addItem(tr(label), key)
        self.fmt_combo.currentIndexChanged.connect(self._reparse)
        top.addWidget(self.path_edit, 1)
        top.addWidget(browse)
        top.addWidget(self.fmt_combo)
        root.addLayout(top)

        # CSV column picker card (visible when format is CSV/TXT)
        self.csv_card, csv_lay = card(root)
        csv_top = QHBoxLayout()
        csv_top.setSpacing(8)
        csv_top.addWidget(QLabel(tr("Delimiter")))
        self.delim_combo = QComboBox()
        for key, label in DELIM_CHOICES:
            self.delim_combo.addItem(tr(label), key)
        self.delim_combo.currentIndexChanged.connect(self._on_csv_structure_change)
        csv_top.addWidget(self.delim_combo)
        self.chk_header = QCheckBox(tr("First row is column names"))
        self.chk_header.setChecked(True)
        self.chk_header.toggled.connect(self._on_csv_structure_change)
        csv_top.addWidget(self.chk_header)
        swap_btn = QPushButton(tr("Swap E / N"))
        swap_btn.clicked.connect(self._swap_en)
        csv_top.addStretch(1)
        csv_top.addWidget(swap_btn)
        csv_lay.addLayout(csv_top)

        pick_row1 = QHBoxLayout()
        pick_row2 = QHBoxLayout()
        self.col_combos = {}
        for idx, (role, label) in enumerate((
            ("point_id", tr("Point ID")),
            ("easting", tr("Easting (X)")),
            ("northing", tr("Northing (Y)")),
            ("elevation", tr("Elevation (Z)")),
            ("code", tr("Code")),
            ("description", tr("Description")),
        )):
            cb = QComboBox()
            cb.currentIndexChanged.connect(self._reparse_csv_columns)
            self.col_combos[role] = cb
            target_row = pick_row1 if idx < 3 else pick_row2
            target_row.addWidget(QLabel(label))
            target_row.addWidget(cb, 1)
        csv_lay.addLayout(pick_row1)
        csv_lay.addLayout(pick_row2)
        self.csv_card.setVisible(False)

        # Summary label
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        self.summary_label.setObjectName("Value")
        root.addWidget(self.summary_label)

        # Tabs: Parsed points preview + Skipped / unrecognised lines
        self.tabs = QTabWidget()
        self.points_table = QTableWidget(0, 6)
        self.points_table.verticalHeader().setVisible(False)
        self.points_table.setHorizontalHeaderLabels([
            tr("Point ID"), tr("Easting"), tr("Northing"), tr("Elevation"), tr("Code"), tr("Description")])
        self.points_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.points_table.setAlternatingRowColors(True)
        self.points_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tabs.addTab(self.points_table, tr("Points"))

        self.skipped_table = QTableWidget(0, 3)
        self.skipped_table.verticalHeader().setVisible(False)
        self.skipped_table.setHorizontalHeaderLabels([tr("Line"), tr("Reason"), tr("Content")])
        self.skipped_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.skipped_table.setAlternatingRowColors(True)
        self.skipped_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.skipped_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.skipped_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tabs.addTab(self.skipped_table, tr("Skipped lines"))
        root.addWidget(self.tabs, 1)

        # CRS & Output card
        _c2, out_lay = card(root)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.crs_widget = QgsProjectionSelectionWidget()
        proj_crs = QgsProject.instance().crs()
        if not proj_crs.isValid():
            proj_crs = next((l.crs() for l in QgsProject.instance().mapLayers().values() if l.crs().isValid()),
                            QgsCoordinateReferenceSystem("EPSG:4326"))
        self.crs_widget.setCrs(proj_crs)
        form.addRow(tr("Coordinate system"), self.crs_widget)

        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText(tr("Output GeoPackage (.gpkg)…"))
        out_browse = QPushButton(tr("Browse…"))
        out_browse.clicked.connect(self._browse_out)
        out_row.addWidget(self.out_edit, 1)
        out_row.addWidget(out_browse)
        form.addRow(tr("GeoPackage"), out_row)
        out_lay.addLayout(form)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        btns = QHBoxLayout()
        self.import_btn = QPushButton(tr("Import Points"))
        self.import_btn.setObjectName("Primary")
        self.import_btn.setEnabled(False)
        self.import_btn.clicked.connect(self._start_import)
        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.clicked.connect(self._cancel_or_close)
        btns.addStretch(1)
        btns.addWidget(self.import_btn)
        btns.addWidget(self.cancel_btn)
        root.addLayout(btns)

        self.refresh_theme()
        if path:
            self.load_file(path)

    def _is_dark(self):
        if self.plugin is not None and hasattr(self.plugin, "theme"):
            return self.plugin.theme.is_dark()
        return self.palette().window().color().lightness() < 128

    def refresh_theme(self):
        dark = self._is_dark()
        tok = self.plugin.theme.tokens() if (self.plugin is not None and hasattr(self.plugin, "theme")) \
            else TOKENS["dark" if dark else "light"]
        self.setStyleSheet(panel_qss(tok, "BiruniFieldbook"))
        rtl_labels(self)

    def _browse(self):
        start = QgsSettings().value(DIR_KEY, "") or os.path.expanduser("~")
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Choose a survey file"), start,
            tr("Survey files") + " (*.gsi *.jxl *.gt7 *.gts *.raw *.sdr *.csv *.txt *.asc);;" +
            tr("All files") + " (*.*)")
        if path:
            QgsSettings().setValue(DIR_KEY, os.path.dirname(path))
            self.load_file(path)

    def _default_output(self, src_path):
        stem = os.path.splitext(os.path.basename(src_path))[0]
        try:
            from ..project import project_gpkg
            pg = project_gpkg()
            if pg:
                return pg
        except Exception:  # noqa: BLE001
            pass
        return os.path.join(os.path.dirname(src_path), f"{stem}_points.gpkg")

    def _browse_out(self):
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save Survey Points"), self.out_edit.text() or os.path.expanduser("~"), "GeoPackage (*.gpkg)")
        if path:
            if not path.lower().endswith(".gpkg"):
                path += ".gpkg"
            self.out_edit.setText(path)

    def _refusal(self):
        """Why these points cannot be saved in the chosen coordinate system, or ""."""
        crs = self.crs_widget.crs()
        if not crs.isValid():
            return ""
        if crs.isGeographic() and fb.not_degrees(self._result.points):
            return tr("These coordinates are not degrees, but {crs} is in degrees. Nothing was saved. Choose the "
                      "coordinate system (zone) the points were surveyed in.").format(crs=crs.authid())
        if self._result.is_geographic and not crs.isGeographic():
            return tr("The file holds latitude and longitude, but {crs} is not in degrees. Nothing was saved. "
                      "Choose WGS 84 (EPSG:4326).").format(crs=crs.authid())
        return ""

    def load_file(self, path):
        if not path or not os.path.isfile(path):
            return
        self.path_edit.setText(path)
        self.out_edit.setText(self._default_output(path))
        self._reparse()

    def _populate_csv_combos(self, headers, mapping):
        self._busy = True
        self._csv_headers = headers
        for role, cb in self.col_combos.items():
            cb.clear()
            cb.addItem(tr("— None —"), None)
            for idx, h in enumerate(headers):
                cb.addItem(f"{idx + 1}: {h}", idx)
            chosen = mapping.get(role)
            if chosen is not None and 0 <= chosen < len(headers):
                cb.setCurrentIndex(chosen + 1)
            else:
                cb.setCurrentIndex(0)
        self._busy = False

    def _csv_columns_from_ui(self):
        return {role: cb.currentData() for role, cb in self.col_combos.items() if cb.currentData() is not None}

    def _on_csv_structure_change(self):
        if self._busy:
            return
        # ticking "first row is column names" is the user's answer; a new delimiter is looked at afresh
        self._reparse(reset_columns=True, detect_header=self.sender() is not self.chk_header)

    def _reparse_csv_columns(self):
        if self._busy:
            return
        self._reparse(reset_columns=False)

    def _swap_en(self):
        e_idx = self.col_combos["easting"].currentIndex()
        n_idx = self.col_combos["northing"].currentIndex()
        self._busy = True
        self.col_combos["easting"].setCurrentIndex(n_idx)
        self.col_combos["northing"].setCurrentIndex(e_idx)
        self._busy = False
        self._reparse(reset_columns=False)

    def _reparse(self, reset_columns=True, detect_header=True):
        path = self.path_edit.text().strip()
        if not path or not os.path.isfile(path):
            return
        fmt = self.fmt_combo.currentData() or "auto"
        try:
            ext = os.path.splitext(path)[1].lower()
            is_jxl = (fmt == "jxl") or (fmt == "auto" and ext == ".jxl")
            if is_jxl:
                self.csv_card.setVisible(False)
                res = fb.parse_jxl(path, is_path=True)
            else:
                text = fb._read_text(path)
                detected = fb.detect_format(text, filename=path) if fmt == "auto" else fmt
                if detected == "csv":
                    self.csv_card.setVisible(True)
                    delim = self.delim_combo.currentData() or None
                    if reset_columns:
                        info = fb.inspect_csv(text, delimiter=delim,
                                              has_header=None if detect_header else self.chk_header.isChecked())
                        self._busy = True
                        self.chk_header.setChecked(info["has_header"])
                        self._busy = False
                        self._populate_csv_combos(info["headers"], info["mapping"])
                    cols = self._csv_columns_from_ui()
                    res = fb.parse_csv(text, delimiter=delim, has_header=self.chk_header.isChecked(), columns=cols)
                else:
                    self.csv_card.setVisible(False)
                    res = fb.parse_text(text, fmt=detected, filename=path)
        except (safe_files.UnsafeFile, Exception) as e:  # noqa: BLE001
            self._result = None
            self.points_table.setRowCount(0)
            self.skipped_table.setRowCount(0)
            self.import_btn.setEnabled(False)
            self.summary_label.setText(tr("Could not read the survey file: {e}").format(e=e))
            return

        self._result = res
        if res.is_geographic:
            self.crs_widget.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self._fill_tables(res)

    def _fill_tables(self, res):
        preview = res.points[:200]
        self.points_table.setRowCount(len(preview))
        for r, pt in enumerate(preview):
            vals = [pt.point_id, f"{pt.easting:.3f}", f"{pt.northing:.3f}",
                    "" if pt.elevation is None else f"{pt.elevation:.3f}", pt.code, pt.description]
            for c, val in enumerate(vals):
                self.points_table.setItem(r, c, QTableWidgetItem(val))

        sk = res.skipped[:200]
        self.skipped_table.setRowCount(len(sk))
        for r, item in enumerate(sk):
            self.skipped_table.setItem(r, 0, QTableWidgetItem(str(item.line_no)))
            why = item.reason
            why = tr(why.text).format(**why.args) if hasattr(why, "text") else tr(why)
            self.skipped_table.setItem(r, 1, QTableWidgetItem(why))
            self.skipped_table.setItem(r, 2, QTableWidgetItem(item.raw.strip()[:120]))

        self.tabs.setTabText(0, tr("Points ({n})").format(n=len(res.points)))
        self.tabs.setTabText(1, tr("Skipped lines ({n})").format(n=res.skipped_count))

        if not res.points:
            self.summary_label.setText(tr("Format: {f} — 0 valid points found ({s} line(s) not understood).").format(
                f=res.format_name, s=res.skipped_count))
            self.import_btn.setEnabled(False)
        else:
            msg = tr("Format: {f} — {n} point(s) ready, {s} line(s) skipped.").format(
                f=res.format_name, n=len(res.points), s=res.skipped_count)
            if res.crs_hint:
                msg += "  " + tr("File CRS note: {c}").format(c=res.crs_hint)
            notes = [tr(w) for w in res.warnings]
            flat = sum(1 for p in res.points if p.elevation is None)
            if 0 < flat < len(res.points):
                notes.append(tr("{n} points have no height: the layer will have no 3D geometry, so that no height "
                                "of 0 is made up. The heights are in the elevation field.").format(n=flat))
            self.summary_label.setText("\n".join([msg] + notes))
            self.import_btn.setEnabled(True)

    def _start_import(self):
        if not self._result or not self._result.points:
            return
        refusal = self._refusal()
        if refusal:
            QMessageBox.warning(self, APP_NAME, refusal)
            return
        out_path = self.out_edit.text().strip()
        if not out_path:
            QMessageBox.warning(self, APP_NAME, tr("Choose an output GeoPackage path."))
            return
        if not out_path.lower().endswith(".gpkg"):
            out_path += ".gpkg"
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        # never replace a layer that is already in the GeoPackage: the project's own file is the default target
        try:
            layer_name = free_names.free_table(
                out_path, os.path.splitext(os.path.basename(self.path_edit.text().strip()))[0] or "survey_points")
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, tr("Could not save the survey points.") + "\n" + str(e))
            return
        crs_wkt = self.crs_widget.crs().toWkt()
        self.import_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self._out_target = (out_path, layer_name)
        self._task = _ExportFieldbookTask(self._result.points, crs_wkt, out_path, layer_name, self._on_export_done)
        self._task.progressChanged.connect(lambda p: self.progress.setValue(int(p)))
        QgsApplication.taskManager().addTask(self._task)

    def _on_export_done(self, ok, error, cancelled):
        self._task = None
        self.progress.setVisible(False)
        self.import_btn.setEnabled(True)
        if cancelled and not ok:
            if error:
                QMessageBox.warning(self, APP_NAME, error)
            self.summary_label.setText(tr("Cancelled."))
            return
        if not ok or error:
            QMessageBox.warning(self, APP_NAME, error or tr("Could not save the survey points."))
            return
        out_path, layer_name = self._out_target
        self.saved_path = out_path
        lyr = QgsVectorLayer(f"{out_path}|layername={layer_name}", layer_name, "ogr")
        if lyr.isValid():
            QgsProject.instance().addMapLayer(lyr)
        msg = tr("Imported {n} survey point(s) ({s} line(s) skipped).").format(
            n=len(self._result.points), s=self._result.skipped_count)
        if self.plugin is not None and hasattr(self.plugin, "iface"):
            self.plugin.iface.messageBar().pushSuccess(APP_NAME, msg)
        self.accept()

    def _cancel_or_close(self):
        if self._task is not None:
            self._task.cancel()
            return
        self.reject()


def open_dialog(plugin, path=None):
    """Open the interactive Survey Field Book import dialog."""
    dlg = FieldbookDialog(plugin=plugin, path=path)
    dlg.exec()
    return dlg
