"""Dialog for the smart table import: pick a file, see what Biruni found, add."""
import html
import os

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject, QgsSettings)
from qgis.gui import QgsCustomDropHandler
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtGui import QBrush, QColor
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                                 QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                                 QTableWidget, QTableWidgetItem, QVBoxLayout)

from . import crs_ui, smart_table as st, theme, widgets
from .i18n import tr
from .project import copy_vector_into_gpkg, project_folder, project_gpkg
from .ui_kit.dialogs import keep_one
from .version import APP_NAME
from .safe_text import bar_text

CRS_KEY = "biruni/smart-table-crs"
DIR_KEY = "biruni/smart-table-dir"
FILTER = "Spreadsheets and text (*.xlsx *.xlsm *.xls *.ods *.csv *.txt *.tsv)"
EXTENSIONS = (".xlsx", ".xlsm", ".xls", ".ods", ".csv", ".txt", ".tsv")


class SmartTableDialog(QDialog):
    def __init__(self, plugin, path=None):
        super().__init__(plugin.iface.mainWindow() if plugin and getattr(plugin, "iface", None) else None)
        self.plugin = plugin
        self.iface = plugin.iface if plugin is not None else None
        self.headers, self.data, self.det = [], [], st.Detection()
        self.numbers = []       # the number in the file of each data row
        self.setObjectName("BiruniSmartTable")
        self.setWindowTitle(tr("Add Points from a Table"))
        self.resize(820, 620)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 12)
        v.setSpacing(10)

        row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setPlaceholderText(tr("Excel, CSV or text file…"))
        self.path.editingFinished.connect(lambda: self.load(self.path.text()))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse)
        self.paste_btn = QPushButton(tr("Paste from clipboard"))
        self.paste_btn.setToolTip(tr("Paste cells copied from Excel, WKT geometries, 'lat, lon' lines or Google Maps links"))
        self.paste_btn.clicked.connect(self.paste_clipboard)
        self.sheet = QComboBox()
        self.sheet.setMinimumWidth(140)
        self.sheet.currentIndexChanged.connect(lambda *_: self._read_sheet())
        row.addWidget(self.path, 1)
        row.addWidget(browse)
        row.addWidget(self.paste_btn)
        row.addWidget(self.sheet)
        v.addLayout(row)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setObjectName("BiruniSummary")
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        self.summary.setMinimumHeight(48)
        v.addWidget(self.summary)

        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.mode = QComboBox()
        for key, label in ((st.GEOGRAPHIC, tr("Longitude / latitude (degrees)")),
                           (st.PROJECTED, tr("Easting / northing (projected: UTM or a local grid)")),
                           (st.PAIR, tr("One column: map link or \"lat, lon\"")),
                           (st.WKT, tr("One column: WKT geometry"))):
            self.mode.addItem(label, key)
        self.mode.currentIndexChanged.connect(self._on_manual_change)
        form.addRow(tr("Coordinates"), self.mode)
        cols = QHBoxLayout()
        self.xcol, self.ycol = QComboBox(), QComboBox()
        self.xlabel, self.ylabel = QLabel(), QLabel()
        swap = QPushButton("↔")
        swap.setToolTip(tr("Swap the two columns"))
        swap.setFixedWidth(36)
        swap.clicked.connect(self._swap)
        for w in (self.xlabel, self.xcol, swap, self.ylabel, self.ycol):
            cols.addWidget(w, 1 if isinstance(w, QComboBox) else 0)
        self.xcol.currentIndexChanged.connect(self._on_manual_change)
        self.ycol.currentIndexChanged.connect(self._on_manual_change)
        form.addRow(tr("Columns"), cols)
        self.crs = crs_ui.field()
        self.crs.crsChanged.connect(lambda *_: self._refresh_summary())
        form.addRow(tr("Coordinate system"), self.crs)
        self.name = QLineEdit()
        form.addRow(tr("Layer name"), self.name)
        if project_folder() is not None:
            self.into_project = QCheckBox(tr("Save into the project database"))
        else:   # no project folder: without a file the points would vanish when the project closes
            self.into_project = QCheckBox(tr("Save to a GeoPackage file (otherwise the points are lost when the "
                                             "project closes)"))
        self.into_project.setChecked(True)
        form.addRow("", self.into_project)
        v.addLayout(form)

        self.table = QTableWidget()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        v.addWidget(self.table, 1)

        bb = QDialogButtonBox()
        self.ok = bb.addButton(tr("Add to map"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setObjectName("Primary")
        bb.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self._add)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self._busy = False
        self.layer = None
        self.refresh_theme()
        if path:
            self.load(path)
        else:
            self._refresh_summary()

    def _tokens(self):
        tm = getattr(self.plugin, "theme", None) if self.plugin is not None else None
        if tm is not None and hasattr(tm, "tokens"):
            return tm.tokens()
        mode = QgsSettings().value(theme.SETTING, "system")
        return theme.TOKENS["dark" if (mode == "dark" or (mode == "system" and theme.system_is_dark())) else "light"]

    def refresh_theme(self):
        self.setStyleSheet(widgets.panel_qss(self._tokens(), "BiruniSmartTable"))
        widgets.rtl_labels(self)

    # ---- loading -------------------------------------------------------------
    def paste_clipboard(self):
        cb = QApplication.clipboard()
        text = cb.text() if cb is not None else ""
        if not text or not text.strip():
            self.summary.setText(f"<span style='color:{self._tokens()['warning']}'>"
                                 + tr("The clipboard is empty. Copy cells from Excel, WKT, coordinates or Google Maps "
                                      "links first.") + "</span>")
            return False
        return self.load_text(text)

    def load_text(self, text, name=None):
        """Load pasted text (Excel cells, WKT, 'lat, lon' lines, Google Maps links) into the dialog."""
        try:
            rows = st.read_text_rows(text)
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return False
        if not rows:
            self.headers, self.data, self.det = [], [], st.Detection()
            self._fill_table()
            self.summary.setText(f"<span style='color:{self._tokens()['warning']}'>"
                                 + tr("No rows were found in the pasted text.") + "</span>")
            self.ok.setEnabled(False)
            return False
        self._busy = True
        self.path.clear()
        self.sheet.clear()
        self.sheet.setVisible(False)
        self._busy = False
        self.name.setText(name or tr("Pasted points"))
        self.headers, self.data = st.split_header(rows)
        self.numbers = st.row_numbers(rows)
        self.det = st.detect(self.headers, self.data)
        self._apply_detection()
        return True
    def _browse(self):
        start = QgsSettings().value(DIR_KEY, os.path.expanduser("~"))
        path, _ = QFileDialog.getOpenFileName(self, tr("Add Points from a Table"), start, FILTER)
        if path:
            QgsSettings().setValue(DIR_KEY, os.path.dirname(path))
            self.load(path)

    def load(self, path):
        if not path or not os.path.exists(path):
            return
        self.path.setText(os.path.normpath(path))
        self.name.setText(os.path.splitext(os.path.basename(path))[0])
        self._busy = True
        self.sheet.clear()
        try:
            sheets = st.list_sheets(path)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, tr("Could not read {p}").format(p=path) + f"\n{e}")
            sheets = []
        self.sheet.addItems(sheets)
        self.sheet.setVisible(len(sheets) > 1)
        self._busy = False
        # the first sheet that has coordinates
        for k, s in enumerate(sheets):
            try:
                h, d = st.split_header(st.read_rows(path, s, limit=300))
            except Exception:  # noqa: BLE001 - _read_sheet says why
                break
            if st.detect(h, d).mode:
                self.sheet.setCurrentIndex(k)
                break
        self._read_sheet()

    def _read_sheet(self):
        if self._busy or not self.path.text():
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rows = st.read_rows(self.path.text(), self.sheet.currentText() or None)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, tr("Could not read {p}").format(p=self.path.text()) + f"\n{e}")
            return
        QApplication.restoreOverrideCursor()
        self.headers, self.data = st.split_header(rows)
        self.numbers = st.row_numbers(rows)
        self.det = st.detect(self.headers, self.data)
        if len(self.sheet) > 1 and self.sheet.currentText():
            self.name.setText(f"{os.path.splitext(os.path.basename(self.path.text()))[0]} - {self.sheet.currentText()}")
        self._apply_detection()

    def _apply_detection(self):
        self._busy = True
        for c in (self.xcol, self.ycol):
            c.clear()
            c.addItems(self.headers)
        if self.det.mode:
            self.mode.setCurrentIndex(self.mode.findData(self.det.mode))
            self.xcol.setCurrentIndex(self.det.x)
            if self.det.y >= 0:
                self.ycol.setCurrentIndex(self.det.y)
        self.crs.setCrs(self._suggest_crs())
        self._busy = False
        self._fill_table()
        self._refresh_summary()

    def _suggest_crs(self):
        if self.det.mode != st.PROJECTED:
            return QgsCoordinateReferenceSystem("EPSG:4326")
        prj_crs = QgsProject.instance().crs()
        if prj_crs.isValid() and not prj_crs.isGeographic() and prj_crs.authid() != "EPSG:3857":
            return prj_crs
        saved = QgsSettings().value(CRS_KEY, "")
        if saved:
            return QgsCoordinateReferenceSystem(saved)
        if self.iface is not None:
            canvas = self.iface.mapCanvas()
            ext = canvas.extent()
            if canvas.layerCount() and ext.width() > 0:
                wgs = QgsCoordinateReferenceSystem("EPSG:4326")
                tr_ = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), wgs, QgsProject.instance())
                c = tr_.transform(ext.center())
                if abs(c.y()) < 84 and ext.width() < 2e6:
                    return QgsCoordinateReferenceSystem(f"EPSG:{st.utm_epsg(c.x(), c.y())}")
        return QgsCoordinateReferenceSystem()

    # ---- manual corrections ------------------------------------------------------
    def _swap(self):
        x, y = self.xcol.currentIndex(), self.ycol.currentIndex()
        self._busy = True
        self.xcol.setCurrentIndex(y)
        self.ycol.setCurrentIndex(x)
        self._busy = False
        self._on_manual_change()

    def _on_manual_change(self, *_):
        if self._busy:
            return
        self.det = st.Detection(mode=self.mode.currentData(), x=self.xcol.currentIndex(), y=self.ycol.currentIndex())
        if self.det.mode == st.GEOGRAPHIC and self.crs.crs().authid() != "EPSG:4326" and \
                not self.crs.crs().isGeographic():
            self.crs.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
        self._fill_table()
        self._refresh_summary()

    # ---- display ---------------------------------------------------------------
    def _fill_table(self):
        shown = self.data[:200]
        self.table.clear()
        self.table.setColumnCount(len(self.headers))
        self.table.setRowCount(len(shown))
        # the numbers of the file, the ones the messages name
        self.table.setVerticalHeaderLabels([str(n) for n in self.numbers[:len(shown)]])
        self.table.setHorizontalHeaderLabels(self.headers)
        hot = {self.xcol.currentIndex()} | ({self.ycol.currentIndex()} if self.mode.currentData() in
                                            (st.GEOGRAPHIC, st.PROJECTED) else set())
        acc = QColor(self._tokens()["accent"])
        acc.setAlpha(45)
        tint = QBrush(acc)
        for r, row in enumerate(shown):
            for c in range(len(self.headers)):
                v = row[c] if c < len(row) else None
                it = QTableWidgetItem("" if v is None else str(v))
                if c in hot:
                    it.setBackground(tint)
                self.table.setItem(r, c, it)
        self.table.resizeColumnsToContents()

    def _refresh_summary(self):
        mode = self.mode.currentData()
        two = mode in (st.GEOGRAPHIC, st.PROJECTED)
        self.ycol.setEnabled(two)
        self.xlabel.setText(tr("Longitude") if mode == st.GEOGRAPHIC else tr("Easting (X)") if two else tr("Column"))
        self.ylabel.setText(tr("Latitude") if mode == st.GEOGRAPHIC else tr("Northing (Y)"))
        self.ylabel.setEnabled(two)
        if not self.headers:
            self.summary.setText(tr("Choose an Excel or CSV file, or paste from the clipboard. Biruni GIS finds the "
                                    "coordinate columns by itself - degrees, degrees-minutes-seconds, UTM, map links "
                                    "or WKT."))
            self.ok.setEnabled(False)
            return
        if not self.det.mode:
            self.summary.setText("<b>" + tr("No coordinate columns were found.") + "</b> " +
                                 tr("Choose the columns below."))
            self.ok.setEnabled(False)
            return
        located = st.locate(self.data, self.det)
        n_ok, n_all = len(located.rows), len(self.data)
        parts = [tr("<b>{ok} of {all} rows</b> have a location.").format(ok=n_ok, all=n_all)]
        warning = f"<span style='color:{self._tokens()['warning']}'>"
        if located.failed:
            parts.append(tr("Rows without a location: {rows}").format(rows=self._row_list(located.failed)) + ".")
        if two and not self.det.sure:
            parts.append(warning + tr("Please check the columns: «{x}» is read as X (longitude or easting) and "
                                      "«{y}» as Y (latitude or northing). ↔ swaps them.").format(
                x=html.escape(self.xcol.currentText()), y=html.escape(self.ycol.currentText())) + "</span>")
        damaged = [k for k, r in enumerate(self.data) if any(isinstance(c, str) and "\ufffd" in c for c in r)]
        if damaged:
            parts.append(warning + tr("Some letters are damaged in rows: {rows}").format(
                rows=self._row_list(damaged)) + "</span>")
        if self.det.dms:
            parts.append(tr("Degrees-minutes-seconds were read."))
        if self.det.swapped:
            parts.append(tr("The columns were named the other way round - Biruni GIS swapped them."))
        if mode == st.PROJECTED and not self.crs.crs().isValid():
            parts.append(f"<span style='color:{self._tokens()['warning']}'>"
                         + tr("Choose the coordinate system of the easting/northing values.") + "</span>")
        where = self._where(located)
        if where:
            parts.append(where)
        self.summary.setText(" ".join(parts))
        self.ok.setEnabled(n_ok > 0 and self.crs.crs().isValid())

    def _row_list(self, indexes):
        numbers = [str(self.numbers[k] if k < len(self.numbers) else k + 1) for k in indexes[:12]]
        return ", ".join(numbers) + ("…" if len(indexes) > 12 else "")

    def _target_gpkg(self, name):
        """The GeoPackage the points are saved in: the project database, or a file the user picks (None = none)."""
        if project_gpkg():
            return project_gpkg()
        start = QgsSettings().value(DIR_KEY, os.path.expanduser("~")) or os.path.expanduser("~")
        path, _ = QFileDialog.getSaveFileName(self, tr("Save the points as a GeoPackage"),
                                              os.path.join(start, name + ".gpkg"), "GeoPackage (*.gpkg)")
        if path and not path.lower().endswith(".gpkg"):
            path += ".gpkg"
        return path or None

    def _where(self, located):
        """Where the points fall, in degrees - a quick sanity check for the CRS."""
        pts = [(x, y) for _, x, y, w in located.rows if w is None][:500]
        if not pts or not self.crs.crs().isValid():
            return ""
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        try:
            t = QgsCoordinateTransform(self.crs.crs(), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
            c = t.transform(QgsPointXY(cx, cy))
        except Exception:
            return f"<span style='color:{self._tokens()['danger']}'>" + tr(
                "These values do not fit the chosen coordinate system.") + "</span>"
        if not (abs(c.y()) <= 90 and abs(c.x()) <= 180):
            return f"<span style='color:{self._tokens()['danger']}'>" + tr(
                "These values do not fit the chosen coordinate system.") + "</span>"
        place = ""
        try:
            from .places import country_at

            place = country_at(c.x(), c.y()) or ""
        except Exception:
            pass
        txt = tr("Centre: {lat}, {lon}").format(lat=f"{c.y():.4f}", lon=f"{c.x():.4f}")
        return txt + (f" — <b>{place}</b>" if place else "")

    # ---- result ----------------------------------------------------------------
    def _add(self):
        name = self.name.text().strip() or tr("Points")
        gpkg = None
        if self.into_project.isChecked():
            gpkg = self._target_gpkg(name)
            if gpkg is None:    # no file chosen: stay in the dialog, nothing is added
                return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            layer, located = st.build_layer(self.headers, self.data, self.det, self.crs.crs(), name)
            layers = [layer] + located.others
            for one in layers:
                if gpkg:
                    copy_vector_into_gpkg(one, gpkg)
                QgsProject.instance().addMapLayer(one)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, APP_NAME, str(e))
            return
        QApplication.restoreOverrideCursor()
        if self.det.mode == st.PROJECTED:
            QgsSettings().setValue(CRS_KEY, self.crs.crs().authid())
        self.layer = layer
        if self.iface is not None:
            canvas = self.iface.mapCanvas()
            t = QgsCoordinateTransform(layer.crs(), canvas.mapSettings().destinationCrs(), QgsProject.instance())
            ext = t.transformBoundingBox(layer.extent())
            for one in located.others:
                ext.combineExtentWith(t.transformBoundingBox(one.extent()))
            ext.scale(1.2)
            if ext.width() == 0:
                ext.grow(500 if not canvas.mapSettings().destinationCrs().isGeographic() else 0.005)
            canvas.setExtent(ext)
            canvas.refresh()
        total = sum(one.featureCount() for one in layers)
        if self.det.mode == st.WKT:
            msg = tr("{n} shapes were added in {k} layers.").format(n=total, k=len(layers))
        else:
            msg = tr("{n} points were added.").format(n=total)
        if located.failed:
            msg += " " + tr("Rows without a location: {rows}").format(rows=self._row_list(located.failed))
        if not gpkg:
            msg += " " + tr("The layer is temporary: it is lost when the project closes unless you save it "
                            "(right-click the layer, Export, Save Features As).")
        if self.iface is not None:
            if located.failed or not gpkg:
                self.iface.messageBar().pushWarning(APP_NAME, bar_text(msg))
            else:
                self.iface.messageBar().pushSuccess(APP_NAME, bar_text(msg))
        self.accept()


def open_dialog(plugin, path=None):
    dlg = SmartTableDialog(plugin, path)
    dlg.show()
    keep_one(plugin, "_smart_dialog", dlg)  # keep a reference while it is open
    return dlg


def has_coordinates(path):
    try:
        for s in st.list_sheets(path):
            h, d = st.split_header(st.read_rows(path, s or None, limit=300))
            if st.detect(h, d).mode:
                return True
    except Exception:
        return False
    return False


class TableDropHandler(QgsCustomDropHandler):
    """Dropping a spreadsheet that has coordinates opens the smart import;
    other tables are left to QGIS (added as plain tables)."""

    def __init__(self, plugin):
        super().__init__()
        self.plugin = plugin

    def customUriProviderKey(self):  # noqa: N802
        return "biruni_smart_table"

    def handleFileDrop(self, path):  # noqa: N802
        if os.path.splitext(path)[1].lower() not in EXTENSIONS or not has_coordinates(path):
            return False
        QTimer.singleShot(0, lambda: open_dialog(self.plugin, path))
        return True
