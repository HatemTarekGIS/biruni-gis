"""Dialogs for choosing CAD layers before CAD to GIS import, and saving vector layers as DXF."""
import json
import os

from qgis.core import (Qgis, QgsApplication, QgsProcessingContext, QgsProcessingFeedback, QgsProject, QgsTask,
                       QgsVectorLayer)
from qgis.gui import QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
                                 QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QProgressBar,
                                 QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..algorithms import cad_to_gis as c2g
from ..free_names import free_path
from ..i18n import tr
from ..survey import dxf as dxfmod
from ..theme import TOKENS
from ..ui_kit.dialogs import only_primary
from ..version import APP_NAME
from ..widgets import card, hint, panel_qss, rtl_labels, title
from . import core, ui


class _ScanTask(QgsTask):
    """Scan a DXF or DWG drawing off the UI thread to list its CAD layers and counts."""

    def __init__(self, path, encoding, on_done):
        super().__init__(tr("Reading CAD layers"), QgsTask.Flag.CanCancel)
        self.path = path
        self.encoding = encoding
        self.on_done = on_done
        self.result = None
        self.error = None

    def run(self):
        try:
            self.result = c2g.scan_cad_layers(self.path, encoding=self.encoding, feedback=self)
            return self.result is not None and not self.isCanceled()
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return False

    def finished(self, ok):
        self.on_done(ok, self.result, self.error, self.isCanceled(), self)


class _ImportTask(QgsTask):
    """Run biruni:cadtogis off the UI thread with progress and cancel."""

    def __init__(self, params, on_done):
        super().__init__(tr("CAD to GIS"), QgsTask.Flag.CanCancel)
        self.params = params
        self.on_done = on_done
        self.result = None
        self.error = None
        self.feedback = QgsProcessingFeedback()

    def run(self):
        import processing

        fb = self.feedback
        fb.progressChanged.connect(lambda p: self.setProgress(p))
        ctx = QgsProcessingContext()
        try:
            self.result = processing.run("biruni:cadtogis", self.params, context=ctx, feedback=fb)
            return not self.isCanceled()
        except Exception as e:  # noqa: BLE001
            self.error = str(e)
            return False

    def cancel(self):
        self.feedback.cancel()      # the running import looks at this, not at the task
        super().cancel()

    def finished(self, ok):
        written = bool(self.result and self.result.get("OUTPUT"))     # too late to cancel: say what happened
        self.on_done(ok or written, self.result, self.error, self.isCanceled() and not written)


class CadImportDialog(QDialog):
    """Inspect a DXF or DWG drawing, choose which CAD layers to import, and write a GeoPackage."""

    def __init__(self, plugin=None, path=None, parent=None):
        super().__init__(parent or (plugin.iface.mainWindow() if plugin and hasattr(plugin, "iface") else None))
        self.plugin = plugin
        self._scan_task = None
        self._import_task = None
        self._layers_info = []
        self._proposed_for = None
        self.output_path = None
        self.setObjectName("BiruniCadImport")
        self.setWindowTitle(tr("CAD to GIS — Choose CAD Layers"))
        self.resize(780, 620)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        root.addWidget(title(tr("CAD to GIS — Choose CAD Layers")))
        root.addWidget(hint(tr("Inspect the CAD layers inside a DXF or DWG drawing and tick only the layers you "
                               "want to import into GeoPackage.")))

        # File & encoding row
        file_row = QHBoxLayout()
        file_row.setSpacing(6)
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText(tr("AutoCAD DXF or DWG drawing…"))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse_in)
        self.enc_combo = QComboBox()
        for code, label in dxfmod.ENCODINGS:
            self.enc_combo.addItem(tr(label), code)
        self.enc_combo.currentIndexChanged.connect(self._rescan)
        file_row.addWidget(self.path_edit, 1)
        file_row.addWidget(browse)
        file_row.addWidget(self.enc_combo)
        root.addLayout(file_row)

        # Filter & selection buttons
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Filter CAD layers…"))
        self.search.textChanged.connect(self._apply_filter)
        btn_all = QPushButton(tr("Select all"))
        btn_all.clicked.connect(lambda: self._set_all(True))
        btn_none = QPushButton(tr("Select none"))
        btn_none.clicked.connect(lambda: self._set_all(False))
        bar.addWidget(self.search, 1)
        bar.addWidget(btn_all)
        bar.addWidget(btn_none)
        root.addLayout(bar)

        # CAD layers table
        self.table = QTableWidget(0, 7)
        self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalHeaderLabels([
            tr("CAD layer"), tr("Total"), tr("Polygons"), tr("Lines"), tr("Points"), tr("Blocks"), tr("Texts")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in range(1, 7):
            self.table.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.itemChanged.connect(self._update_summary)
        root.addWidget(self.table, 1)

        self.summary = hint("")
        root.addWidget(self.summary)

        # Options card
        _c, lay = card(root)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.crs_widget = QgsProjectionSelectionWidget()
        proj_crs = QgsProject.instance().crs()
        if not proj_crs.isValid():
            proj_crs = next((l.crs() for l in QgsProject.instance().mapLayers().values() if l.crs().isValid()),
                            proj_crs)
        if proj_crs.isValid():
            self.crs_widget.setCrs(proj_crs)
        form.addRow(tr("Coordinate system"), self.crs_widget)

        self.split_combo = QComboBox()
        for s in c2g.SPLIT:
            self.split_combo.addItem(tr(s))
        form.addRow(tr("Output layers"), self.split_combo)

        opts_row = QHBoxLayout()
        self.chk_labels = QCheckBox(tr("Texts inside polygons as label"))
        self.chk_labels.setChecked(True)
        self.chk_build = QCheckBox(tr("Build polygons from lines"))
        self.chk_curves = QCheckBox(tr("Keep arcs as true curves"))
        self.chk_curves.setChecked(True)
        opts_row.addWidget(self.chk_labels)
        opts_row.addWidget(self.chk_build)
        opts_row.addWidget(self.chk_curves)
        form.addRow("", opts_row)
        self.chk_units = QCheckBox("")
        self.chk_units.setVisible(False)
        form.addRow("", self.chk_units)
        self._insunits = 0
        self.crs_widget.crsChanged.connect(lambda _c: self._update_units())

        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText(tr("Output GeoPackage (.gpkg)…"))
        out_browse = QPushButton(tr("Browse…"))
        out_browse.clicked.connect(self._browse_out)
        out_row.addWidget(self.out_edit, 1)
        out_row.addWidget(out_browse)
        form.addRow(tr("GeoPackage"), out_row)
        lay.addLayout(form)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        btns = QHBoxLayout()
        self.import_btn = QPushButton(tr("Import Selected Layers"))
        self.import_btn.setObjectName("Primary")
        self.import_btn.setEnabled(False)
        self.import_btn.clicked.connect(self._start_import)
        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.clicked.connect(self._cancel_or_close)
        btns.addStretch(1)
        btns.addWidget(self.import_btn)
        btns.addWidget(self.cancel_btn)
        root.addLayout(btns)
        only_primary(self)      # no button answers Enter typed in the layer filter: it opened a file window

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
        self.setStyleSheet(panel_qss(tok, "BiruniCadImport"))
        rtl_labels(self)

    def _browse_in(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Choose a CAD drawing"), ui._dir(),
            "AutoCAD (*.dxf *.DXF *.dwg *.DWG);;DXF (*.dxf *.DXF);;DWG (*.dwg *.DWG)")
        if path:
            ui._remember(path)
            self.load_file(path)

    def _default_gpkg(self, src_path):
        stem = os.path.splitext(os.path.basename(src_path))[0]
        folder = os.path.dirname(src_path)
        try:
            from ..project import project_folder
            pf = project_folder()
            if pf:
                folder = os.path.join(pf, "data")
                os.makedirs(folder, exist_ok=True)
        except Exception:  # noqa: BLE001
            pass
        return free_path(os.path.join(folder, f"{stem}.gpkg"))

    def _browse_out(self):
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save GeoPackage"), self.out_edit.text() or ui._dir(), "GeoPackage (*.gpkg)",
            options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            if not path.lower().endswith(".gpkg"):
                path += ".gpkg"
            self.out_edit.setText(path)

    def load_file(self, path, synchronous=False):
        if not path or not os.path.exists(path):
            return
        self.path_edit.setText(path)
        if path != self._proposed_for or not self.out_edit.text().strip():      # not on a new encoding
            self.out_edit.setText(self._default_gpkg(path))
            self._proposed_for = path
        enc = self.enc_combo.currentData() or ""
        if synchronous:
            try:
                res = c2g.scan_cad_layers(path, encoding=enc)
            except Exception as e:  # noqa: BLE001
                self._on_scan_done(False, None, str(e), False)
                return
            self._on_scan_done(True, res, None, False)
            return
        if self._scan_task is not None:
            self._scan_task.cancel()
        self.import_btn.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.setVisible(True)
        self.summary.setText(tr("Reading CAD layers…"))
        self._scan_task = _ScanTask(path, enc, self._on_scan_done)
        QgsApplication.taskManager().addTask(self._scan_task)

    def _rescan(self):
        p = self.path_edit.text().strip()
        if p and os.path.exists(p):
            self.load_file(p)

    def _on_scan_done(self, ok, info, error, cancelled, task=None):
        if task is not None and task is not self._scan_task:
            return      # an older scan, replaced by a newer one
        self._scan_task = None
        self.progress.setVisible(False)
        self.progress.setRange(0, 100)
        if cancelled:
            self.summary.setText(tr("Cancelled."))
            return
        if not ok or not info:
            self._layers_info = []
            self.table.setRowCount(0)
            self.import_btn.setEnabled(False)
            self.summary.setText(error or tr("Could not read the CAD drawing."))
            return
        self._layers_info = info["layers"]
        self._insunits = info.get("insunits", 0)
        self._update_units()
        self.table.blockSignals(True)
        self.table.setRowCount(len(self._layers_info))
        for row, rec in enumerate(self._layers_info):
            item = QTableWidgetItem(rec["name"])
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(row, 0, item)
            for col, key in enumerate(("total", "polygons", "lines", "points", "blocks", "texts"), 1):
                ci = QTableWidgetItem(str(rec[key]))
                ci.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, ci)
        self.table.blockSignals(False)
        self._apply_filter()
        self._update_summary()

    def _update_units(self):
        """Offer to convert when the drawing names another unit than the coordinate system's."""
        other = c2g.unit_factor(self._insunits, self.crs_widget.crs()) is not None
        self.chk_units.setVisible(other)
        if other:
            self.chk_units.setText(tr("The drawing's unit is {u}: convert it to the coordinate system's unit").format(
                u=c2g.unit_name(self._insunits)))
        else:
            self.chk_units.setChecked(False)

    def _apply_filter(self):
        needle = self.search.text().strip().casefold()
        for row in range(self.table.rowCount()):
            it = self.table.item(row, 0)
            show = not needle or (it is not None and needle in it.text().casefold())
            self.table.setRowHidden(row, not show)

    def _set_all(self, checked):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.table.blockSignals(True)
        for row in range(self.table.rowCount()):
            if not self.table.isRowHidden(row):
                it = self.table.item(row, 0)
                if it is not None:
                    it.setCheckState(state)
        self.table.blockSignals(False)
        self._update_summary()

    def selected_layers(self):
        out = []
        for row in range(self.table.rowCount()):
            it = self.table.item(row, 0)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                out.append(it.text())
        return out

    def _update_summary(self):
        sel = self.selected_layers()
        sel_set = set(sel)
        ent = sum(r["total"] for r in self._layers_info if r["name"] in sel_set)
        total_layers = len(self._layers_info)
        if total_layers == 0:
            self.summary.setText(tr("No drawing entities found."))
            self.import_btn.setEnabled(False)
            return
        self.summary.setText(tr("{k} of {m} CAD layers selected ({n} entities).").format(
            k=len(sel), m=total_layers, n=ent))
        self.import_btn.setEnabled(len(sel) > 0)

    def _start_import(self):
        sel = self.selected_layers()
        if not sel:
            QMessageBox.warning(self, APP_NAME, tr("Choose at least one CAD layer to import."))
            return
        out_path = self.out_edit.text().strip()
        if not out_path:
            QMessageBox.warning(self, APP_NAME, tr("Choose an output GeoPackage path."))
            return
        if os.path.exists(out_path) and QMessageBox.question(
                self, APP_NAME, tr("«{f}» already exists and may hold other layers. Replace the whole file?").format(
                    f=os.path.basename(out_path))) != QMessageBox.StandardButton.Yes:
            return
        os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
        sel_param = "" if len(sel) == len(self._layers_info) else json.dumps(sel, ensure_ascii=False)
        params = {
            "INPUT": self.path_edit.text().strip(),
            "CRS": self.crs_widget.crs(),
            "SPLIT": self.split_combo.currentIndex(),
            "SELECTED_LAYERS": sel_param,
            "LABELS": self.chk_labels.isChecked(),
            "BUILD_POLYGONS": self.chk_build.isChecked(),
            "KEEP_CURVES": self.chk_curves.isChecked(),
            "ENCODING": self.enc_combo.currentIndex(),
            "SCALE_UNITS": self.chk_units.isChecked(),
            "OUTPUT": out_path,
        }
        self.import_btn.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self._import_task = _ImportTask(params, self._on_import_done)
        self._import_task.progressChanged.connect(lambda p: self.progress.setValue(int(p)))
        QgsApplication.taskManager().addTask(self._import_task)

    def _on_import_done(self, ok, result, error, cancelled):
        self._import_task = None
        self.progress.setVisible(False)
        self.import_btn.setEnabled(True)
        if cancelled:
            self.summary.setText(tr("Cancelled."))
            return
        if not ok or error or not result:
            QMessageBox.warning(self, APP_NAME, error or tr("The CAD drawing could not be imported."))
            return
        out_path = result["OUTPUT"]
        self.output_path = out_path
        proj = QgsProject.instance()
        root = proj.layerTreeRoot()
        group_name = os.path.splitext(os.path.basename(self.path_edit.text().strip()))[0]
        grp = root.insertGroup(0, group_name)
        for table in result.get("LAYERS", []):
            lyr = QgsVectorLayer(f"{out_path}|layername={table}", table, "ogr")
            if lyr.isValid():
                proj.addMapLayer(lyr, False)
                grp.addLayer(lyr)
        msg = tr("Imported {n} layer(s) into «{f}».").format(
            n=len(result.get("LAYERS", [])), f=os.path.basename(out_path))
        if self.plugin is not None and hasattr(self.plugin, "iface"):
            self.plugin.iface.messageBar().pushSuccess(APP_NAME, msg)
        if result.get("NOTES"):
            QMessageBox.information(self, APP_NAME, "\n\n".join(result["NOTES"]))
        self.accept()

    def _cancel_or_close(self):
        if self._scan_task is not None:
            self._scan_task.cancel()
        if self._import_task is not None:
            self._import_task.cancel()
            return
        self.reject()


class SaveDxfDialog(QDialog):
    """Choose vector layers, CRS and label export, then write an AutoCAD DXF (Windows-1256 for Arabic)."""

    def __init__(self, plugin=None, selected=None, parent=None):
        super().__init__(parent or (plugin.iface.mainWindow() if plugin and hasattr(plugin, "iface") else None))
        self.plugin = plugin
        self.saved_path = None
        self._confirmed = None       # a path the file window has already asked about
        self.setObjectName("BiruniSaveDxf")
        self.setWindowTitle(tr("Save Layers as DXF"))
        self.resize(560, 470)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        root.addWidget(title(tr("Save Layers as DXF")))
        root.addWidget(hint(tr("Writes an AutoCAD DXF in Windows-1256 so Arabic layer names and labels keep their "
                               "letters in AutoCAD.")))

        self.table = QTableWidget(0, 2)
        self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalHeaderLabels([tr("Layer"), tr("Features")])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        root.addWidget(self.table, 1)

        self._layers = [l for l in QgsProject.instance().mapLayers().values() if isinstance(l, QgsVectorLayer)]
        sel_ids = {l.id() for l in (selected or [])}
        self.table.setRowCount(len(self._layers))
        for row, lyr in enumerate(self._layers):
            it = QTableWidgetItem(lyr.name())
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            checked = (lyr.id() in sel_ids) if sel_ids else True
            it.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, it)
            ci = QTableWidgetItem(str(max(0, lyr.featureCount())))
            ci.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 1, ci)

        _c, lay = card(root)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.crs_widget = QgsProjectionSelectionWidget()
        default_crs = (selected[0].crs() if selected else
                       (self._layers[0].crs() if self._layers else QgsProject.instance().crs()))
        self.crs_widget.setCrs(default_crs)
        form.addRow(tr("Coordinate system"), self.crs_widget)

        self.chk_labels = QCheckBox(tr("Include map labels and symbology"))
        self.chk_labels.setChecked(True)
        form.addRow("", self.chk_labels)

        out_row = QHBoxLayout()
        out_row.setSpacing(6)
        base = (selected[0].name() if selected else (self._layers[0].name() if self._layers else "drawing"))
        self.out_edit = QLineEdit(os.path.join(ui._dir(), base + ".dxf"))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse)
        out_row.addWidget(self.out_edit, 1)
        out_row.addWidget(browse)
        form.addRow(tr("DXF file"), out_row)
        lay.addLayout(form)

        btns = QHBoxLayout()
        save_btn = QPushButton(tr("Save as DXF"))
        save_btn.setObjectName("Primary")
        save_btn.clicked.connect(self._save)
        cancel_btn = QPushButton(tr("Cancel"))
        cancel_btn.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(save_btn)
        btns.addWidget(cancel_btn)
        root.addLayout(btns)
        only_primary(self)      # no button answers Enter typed in a field: it opened a file window

        self.refresh_theme()

    def _is_dark(self):
        if self.plugin is not None and hasattr(self.plugin, "theme"):
            return self.plugin.theme.is_dark()
        return self.palette().window().color().lightness() < 128

    def refresh_theme(self):
        dark = self._is_dark()
        tok = self.plugin.theme.tokens() if (self.plugin is not None and hasattr(self.plugin, "theme")) \
            else TOKENS["dark" if dark else "light"]
        self.setStyleSheet(panel_qss(tok, "BiruniSaveDxf"))
        rtl_labels(self)

    def _browse(self):
        path, _ = QFileDialog.getSaveFileName(self, tr("Save Layers as DXF"), self.out_edit.text(), "AutoCAD DXF (*.dxf)")
        if path:
            if not path.lower().endswith(".dxf"):
                path += ".dxf"
            self.out_edit.setText(path)
            self._confirmed = path

    def chosen_layers(self):
        out = []
        for row, lyr in enumerate(self._layers):
            it = self.table.item(row, 0)
            if it is not None and it.checkState() == Qt.CheckState.Checked:
                out.append(lyr)
        return out

    def _save(self):
        layers = self.chosen_layers()
        if not layers:
            QMessageBox.warning(self, APP_NAME, tr("Choose at least one vector layer."))
            return
        path = self.out_edit.text().strip()
        if not path:
            QMessageBox.warning(self, APP_NAME, tr("Choose where to save the DXF file."))
            return
        if not path.lower().endswith(".dxf"):
            path += ".dxf"
        if os.path.exists(path) and path != self._confirmed and QMessageBox.question(
                self, APP_NAME, tr("«{f}» already exists. Replace it?").format(
                    f=os.path.basename(path))) != QMessageBox.StandardButton.Yes:
            return
        ui._remember(path)
        try:
            ui.export_layers_dxf(layers, path, crs=self.crs_widget.crs(),
                                 include_labels=self.chk_labels.isChecked())
        except (core.DwgError, OSError) as e:
            QMessageBox.warning(self, APP_NAME, tr("The DXF could not be written: {e}").format(e=e))
            return
        self.saved_path = path
        if self.plugin is not None and hasattr(self.plugin, "iface"):
            self.plugin.iface.messageBar().pushSuccess(
                APP_NAME, tr("Saved «{f}» as DXF ({n} layer(s), Arabic text kept).").format(
                    f=os.path.basename(path), n=len(layers)))
        self.accept()
