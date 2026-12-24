"""Export several vector layers to an Esri File Geodatabase (.gdb) using GDAL's OpenFileGDB driver.

Keeps Arabic field aliases (AlternativeName) and layer aliases (LAYER_ALIAS),
writes atomically to a temporary .gdb before moving into place, supports
progress and Cancel off the UI thread, and produces a clear per-layer report.
"""
import os
import re
from dataclasses import dataclass, field

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsProcessing, QgsProcessingAlgRunnerTask,
                       QgsProcessingContext, QgsProcessingException, QgsProcessingFeedback,
                       QgsProcessingParameterBoolean, QgsProcessingParameterCrs, QgsProcessingParameterFileDestination,
                       QgsProcessingParameterMultipleLayers, QgsProject, QgsSettings, QgsVectorFileWriter,
                       QgsVectorLayer)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
                                 QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                                 QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from . import project as bp, row_count, safe_write, theme, widgets
from .algorithms.base import BiruniAlgorithm
from .i18n import tr
from .version import APP_NAME
from .safe_text import bar_text

_LAST_DIR = "biruni/export-gdb-dir"


def _tokens(plugin=None):
    tm = getattr(plugin, "theme", None) if plugin is not None else None
    if tm is not None and hasattr(tm, "tokens"):
        return tm.tokens()
    mode = QgsSettings().value(theme.SETTING, "system")
    return theme.TOKENS["dark" if (mode == "dark" or (mode == "system" and theme.system_is_dark())) else "light"]


@dataclass
class GdbExportReport:
    path: str
    exported: list = field(default_factory=list)   # [{"layer", "table", "features", "aliases"}]
    skipped: list = field(default_factory=list)    # [(layer_name, reason)]
    failed: list = field(default_factory=list)     # [(layer_name, reason)]
    cancelled: bool = False
    kept_old: bool = False      # some layers failed: the geodatabase that was there is unchanged

    def total_features(self):
        return sum(e["features"] for e in self.exported)

    def total_aliases(self):
        return sum(e["aliases"] for e in self.exported)


def _ascii_gdb_table_name(name, used):
    """ASCII-only File Geodatabase table name fallback."""
    stem = re.sub(r"[^A-Za-z0-9_]+", "_", (name or "")).strip("_")
    if not stem:
        base = "layer"
    elif stem[0].isdigit() or stem.lower().startswith(("gdb_", "sde_", "delta_")):
        base = f"L_{stem}"
    else:
        base = stem
    base = base[:100]
    cand, k = base, 2
    while cand.casefold() in used:
        suffix = f"_{k}"
        cand, k = f"{base[:100 - len(suffix)]}{suffix}", k + 1
    used.add(cand.casefold())
    return cand


def gdb_table_name(name, used):
    """Valid, unique File Geodatabase table name (Unicode letters/digits/underscore, <=160 chars, no leading digit
    or reserved gdb_/sde_/delta_ prefix)."""
    stem = re.sub(r"[^\w]+", "_", (name or ""), flags=re.UNICODE).strip("_")
    if not stem:
        base = "layer"
    elif stem[0].isdigit() or stem.lower().startswith(("gdb_", "sde_", "delta_")):
        base = f"L_{stem}"
    else:
        base = stem
    base = base[:160]
    cand, k = base, 2
    while cand.casefold() in used:
        suffix = f"_{k}"
        cand, k = f"{base[:160 - len(suffix)]}{suffix}", k + 1
    used.add(cand.casefold())
    return cand


def _layer_exists_ogr(gdb_path, table_name):
    """Verify via OGR that ``table_name`` round-trips inside ``gdb_path``."""
    from osgeo import gdal

    with gdal.ExceptionMgr(useExceptions=False):
        ds = gdal.OpenEx(gdb_path, gdal.OF_VECTOR | gdal.OF_READONLY)
        if ds is None:
            return False
        try:
            return ds.GetLayerByName(table_name) is not None
        finally:
            ds = None


def _apply_aliases_ogr(gdb_path, table_name, aliases):
    """Ensure every non-empty field alias is stored as AlternativeName in OpenFileGDB. Returns count kept."""
    if not aliases:
        return 0
    from osgeo import gdal, ogr

    kept = 0
    with gdal.ExceptionMgr(useExceptions=False):
        ds = gdal.OpenEx(gdb_path, gdal.OF_VECTOR | gdal.OF_UPDATE)
        if ds is None:
            return 0
        try:
            lyr = ds.GetLayerByName(table_name)
            if lyr is None:
                return 0
            defn = lyr.GetLayerDefn()
            for i in range(defn.GetFieldCount()):
                fd = defn.GetFieldDefn(i)
                fname = fd.GetName()
                wanted = aliases.get(fname) or aliases.get(fname.lower())
                if not wanted:
                    continue
                if fd.GetAlternativeName() == wanted:
                    kept += 1
                    continue
                new_fd = ogr.FieldDefn(fname, fd.GetType())
                new_fd.SetWidth(fd.GetWidth())
                new_fd.SetPrecision(fd.GetPrecision())
                new_fd.SetAlternativeName(wanted)
                if lyr.AlterFieldDefn(i, new_fd, ogr.ALTER_ALTERNATIVE_NAME_FLAG) == 0:
                    kept += 1
        finally:
            ds = None
    return kept


def export_layers_to_gdb(layers, out_path, overwrite=True, only_selected=False, target_crs=None,
                         transform_context=None, feedback=None, arcgis_pro_32=False):
    """Export ``layers`` (list of QgsVectorLayer) into a File Geodatabase folder ``out_path`` (.gdb).

    Writes into a temporary .gdb beside it and moves it into place only on success, so an existing .gdb is never
    damaged on error or cancel. When a layer failed or was skipped, an existing .gdb is left as it is
    (``report.kept_old``). One that the open map reads is refused (safe_write.OutputInUse).
    Returns GdbExportReport.
    """
    out_path = (out_path or "").strip()
    if not out_path:
        raise ValueError(tr("Choose an output File Geodatabase (.gdb) path."))
    if not out_path.lower().endswith(".gdb"):
        out_path += ".gdb"
    out_path = os.path.abspath(out_path)
    if os.path.exists(out_path) and not overwrite:
        raise FileExistsError(tr("A File Geodatabase already exists at {p}.").format(p=out_path))
    home = os.path.normcase(out_path)
    for lyr in layers or []:
        if os.path.normcase(os.path.abspath(lyr.source().split("|")[0])) == home:
            raise ValueError(tr("The layer «{n}» lives in this geodatabase. Choose another name for the copy.").format(
                n=lyr.name()))
    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    report = GdbExportReport(path=out_path)
    if not layers:
        report.skipped.append((tr("(none)"), tr("no vector layers selected")))
        return report

    tc = transform_context or QgsProject.instance().transformContext()
    used = set()
    total = max(len(layers), 1)

    class Leave(Exception):
        """Nothing goes into place."""

    def write(tmp_gdb):
        for idx, lyr in enumerate(layers):
            if feedback is not None and feedback.isCanceled():
                report.cancelled = True
                raise Leave
            if not isinstance(lyr, QgsVectorLayer):
                report.skipped.append((getattr(lyr, "name", lambda: str(lyr))(), tr("not a vector layer")))
                continue
            if not lyr.isValid():
                report.skipped.append((lyr.name(), tr("layer is invalid or its data is missing")))
                continue
            if feedback is not None:
                feedback.setProgress(int(100 * idx / total))
                feedback.pushInfo(tr("Exporting {name}…").format(name=lyr.name()))

            table = gdb_table_name(lyr.name(), used)
            target_ver = "ARCGIS_PRO_3_2_OR_LATER" if arcgis_pro_32 else "ALL"
            opts = QgsVectorFileWriter.SaveVectorOptions()
            opts.driverName = "OpenFileGDB"
            opts.fileEncoding = "UTF-8"
            opts.layerName = table
            opts.onlySelectedFeatures = bool(only_selected)
            opts.layerOptions = [f"TARGET_ARCGIS_VERSION={target_ver}", f"LAYER_ALIAS={lyr.name()}"]
            if isinstance(target_crs, QgsCoordinateReferenceSystem) and target_crs.isValid():
                from qgis.core import QgsCoordinateTransform

                opts.ct = QgsCoordinateTransform(lyr.crs(), target_crs, tc)
            opts.actionOnExistingFile = (
                QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                if os.path.isdir(tmp_gdb)
                else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile
            )
            err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(lyr, tmp_gdb, tc, opts)
            if err != QgsVectorFileWriter.WriterError.NoError:
                report.failed.append((lyr.name(), msg or tr("write failed")))
                continue
            if not _layer_exists_ogr(tmp_gdb, table):
                fallback = _ascii_gdb_table_name(lyr.name(), used)
                opts.layerName = fallback
                opts.actionOnExistingFile = (
                    QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                    if os.path.isdir(tmp_gdb)
                    else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile
                )
                err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(lyr, tmp_gdb, tc, opts)
                if err != QgsVectorFileWriter.WriterError.NoError:
                    report.failed.append((lyr.name(), msg or tr("write failed")))
                    continue
                if feedback is not None:
                    feedback.pushWarning(f"{lyr.name()}: {table} -> {fallback}")
                table = fallback

            # Collect field aliases (exact and lower-case fallback) and ensure they are stored in OpenFileGDB
            aliases = {}
            for i, fld in enumerate(lyr.fields()):
                al = (lyr.attributeAlias(i) or fld.alias() or "").strip()
                if al:
                    aliases[fld.name()] = al
                    aliases.setdefault(fld.name().lower(), al)
            kept = _apply_aliases_ogr(tmp_gdb, table, aliases)
            feat_count = lyr.selectedFeatureCount() if only_selected else row_count.count(lyr)
            report.exported.append({
                "layer": lyr.name(),
                "table": table,
                "features": max(0, int(feat_count)),
                "aliases": kept,
            })

    had_old = os.path.exists(out_path)
    try:
        with safe_write.safe_output(out_path) as out:
            write(out.tmp)
            if feedback is not None and feedback.isCanceled():
                report.cancelled = True
                raise Leave
            if not report.exported:
                raise Leave
            if had_old and (report.failed or report.skipped):   # a partial copy never replaces a complete one
                report.kept_old = True
                raise Leave
    except Leave:
        return report
    if feedback is not None:
        feedback.setProgress(100)
    return report


def kept_message(report):
    return tr("Some layers could not be exported ({layers}). The existing {file} was not changed. Fix or leave out "
              "those layers, then export again.").format(
        layers=", ".join(f"{n}: {w}" for n, w in report.failed + report.skipped), file=os.path.basename(report.path))


# ---- Processing algorithm -------------------------------------------------------------------------------
class ExportToFileGdb(BiruniAlgorithm):
    ID = "exportgdb"
    NAME = "Export Layers to File Geodatabase (.gdb)"
    GROUP = "Data"
    GROUP_ID = "data"
    HELP = ("Exports one or more vector layers into an Esri File Geodatabase (.gdb) using GDAL's OpenFileGDB "
            "writer. Arabic layer and field aliases are preserved.")

    LAYERS = "LAYERS"
    OUTPUT = "OUTPUT"
    SELECTED_ONLY = "SELECTED_ONLY"
    CRS = "CRS"
    PRO_32 = "PRO_32"
    last_kept = None    # a run that kept the old geodatabase ends with an error: its report, for the dialog

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterMultipleLayers(
            self.LAYERS, tr("Layers to export"), QgsProcessing.SourceType.TypeVector))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.OUTPUT, tr("Output File Geodatabase (.gdb)"), tr("File Geodatabase (*.gdb)")))
        self.addParameter(QgsProcessingParameterBoolean(
            self.SELECTED_ONLY, tr("Selected features only"), defaultValue=False))
        self.addParameter(QgsProcessingParameterCrs(
            self.CRS, tr("Target coordinate system (optional)"), optional=True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.PRO_32, tr("For ArcGIS Pro 3.2 or later (true date fields)"), defaultValue=False))

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        layers = self.parameterAsLayerList(parameters, self.LAYERS, context)
        out = self.parameterAsFileOutput(parameters, self.OUTPUT, context)
        selected_only = self.parameterAsBoolean(parameters, self.SELECTED_ONLY, context)
        crs = self.parameterAsCrs(parameters, self.CRS, context)
        pro_32 = self.parameterAsBoolean(parameters, self.PRO_32, context)
        if not layers:
            raise QgsProcessingException(tr("Choose at least one vector layer to export."))
        try:
            report = export_layers_to_gdb(
                layers, out, overwrite=True, only_selected=selected_only,
                target_crs=crs if crs.isValid() else None,
                transform_context=context.transformContext(), feedback=feedback, arcgis_pro_32=pro_32)
        except safe_write.OutputInUse as e:
            raise QgsProcessingException(str(e))
        if report.kept_old:
            ExportToFileGdb.last_kept = report
            raise QgsProcessingException(kept_message(report))
        if report.cancelled:
            raise QgsProcessingException(tr("Export was cancelled."))
        if not report.exported:
            reasons = "; ".join(f"{n}: {w}" for n, w in report.failed + report.skipped)
            raise QgsProcessingException(tr("No layers were exported ({r}).").format(r=reasons or tr("unknown error")))
        for e in report.exported:
            feedback.pushInfo(tr("{layer} -> {table} ({n} features, {a} aliases kept)").format(
                layer=e["layer"], table=e["table"], n=e["features"], a=e["aliases"]))
        for n, w in report.skipped + report.failed:
            feedback.pushWarning(f"{n}: {w}")
        return {
            self.OUTPUT: report.path,
            "EXPORTED": len(report.exported),
            "SKIPPED": len(report.skipped),
            "FAILED": len(report.failed),
            "ALIASES": report.total_aliases(),
            "REPORT": report,
        }


# ---- UI dialog ------------------------------------------------------------------------------------------
class ExportGdbDialog(QDialog):
    """Pick several vector layers, choose a .gdb output, export off the UI thread with progress and Cancel."""

    def __init__(self, plugin=None, parent=None):
        win = parent or (plugin.iface.mainWindow() if plugin and getattr(plugin, "iface", None) else None)
        super().__init__(win)
        self.plugin = plugin
        self._task = None
        self._feedback = None
        self.report = None
        self.setObjectName("BiruniExportGdb")
        self.setWindowTitle(tr("Export Layers to File Geodatabase (.gdb)"))
        self.resize(640, 520)

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(10)
        v.addWidget(widgets.title(tr("Export Layers to File Geodatabase (.gdb)")))
        v.addWidget(widgets.hint(tr(
            "Exports the checked vector layers into one Esri File Geodatabase (.gdb) with GDAL's OpenFileGDB "
            "writer, keeping Arabic field aliases.")))

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        for lyr in QgsProject.instance().mapLayers().values():
            if isinstance(lyr, QgsVectorLayer) and lyr.isValid():
                n = row_count.shown(lyr)
                it = QListWidgetItem(lyr.name() if n is None else f"{lyr.name()} ({n})")
                it.setData(Qt.ItemDataRole.UserRole, lyr.id())
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Checked)
                self.list.addItem(it)
        v.addWidget(self.list, 1)

        sel_row = QHBoxLayout()
        b_all = QPushButton(tr("Select all"))
        b_all.clicked.connect(lambda: self._set_all(True))
        b_none = QPushButton(tr("Clear"))
        b_none.clicked.connect(lambda: self._set_all(False))
        self.selected_only = QCheckBox(tr("Selected features only"))
        sel_row.addWidget(b_all)
        sel_row.addWidget(b_none)
        sel_row.addStretch(1)
        sel_row.addWidget(self.selected_only)
        v.addLayout(sel_row)

        self.pro_32 = QCheckBox(tr("For ArcGIS Pro 3.2 or later (true date fields)"))
        v.addWidget(self.pro_32)

        out_row = QHBoxLayout()
        self.out_edit = QLineEdit(self._default_out())
        self.out_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.out_edit.setPlaceholderText(tr("Output folder ending in .gdb…"))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse)
        out_row.addWidget(QLabel(tr("Output .gdb")))
        out_row.addWidget(self.out_edit, 1)
        out_row.addWidget(browse)
        v.addLayout(out_row)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setVisible(False)
        v.addWidget(self.progress)

        self.status = QLabel()
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        v.addWidget(self.status)

        self.report_tree = QTreeWidget()
        self.report_tree.setHeaderLabels([tr("Layer"), tr("GDB table"), tr("Features"), tr("Aliases kept"), tr("Status")])
        self.report_tree.setRootIsDecorated(False)
        self.report_tree.setVisible(False)
        self.report_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        v.addWidget(self.report_tree, 1)

        bb = QDialogButtonBox()
        self.export_btn = bb.addButton(tr("Export"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.export_btn.setObjectName("Primary")
        self.cancel_btn = bb.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        self.export_btn.clicked.connect(self.start_export)
        self.cancel_btn.clicked.connect(self._on_cancel)
        v.addWidget(bb)

        self.export_btn.setEnabled(self.list.count() > 0)
        if self.list.count() == 0:
            self.status.setText(tr("There are no vector layers in the project to export."))
        self.refresh_theme()

    def refresh_theme(self):
        self.setStyleSheet(widgets.panel_qss(_tokens(self.plugin), "BiruniExportGdb"))
        widgets.rtl_labels(self)

    def _default_out(self):
        folder = bp.project_folder()
        prj = QgsProject.instance()
        stem = bp.safe_name(prj.title() or (os.path.splitext(os.path.basename(prj.fileName()))[0] if prj.fileName()
                                            else "export")) or "export"
        if folder:
            return os.path.join(folder, "exports", f"{stem}.gdb")
        base = QgsSettings().value(_LAST_DIR, os.path.expanduser("~")) or os.path.expanduser("~")
        return os.path.join(base, f"{stem}.gdb")

    def _set_all(self, checked):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(state)

    def _browse(self):
        start = self.out_edit.text().strip() or self._default_out()
        path, _ = QFileDialog.getSaveFileName(self, tr("Export to File Geodatabase"), start,
                                              tr("File Geodatabase (*.gdb)"))
        if path:
            if not path.lower().endswith(".gdb"):
                path += ".gdb"
            self.out_edit.setText(os.path.normpath(path))
            QgsSettings().setValue(_LAST_DIR, os.path.dirname(path))

    def chosen_layer_ids(self):
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.CheckState.Checked]

    def start_export(self):
        ids = self.chosen_layer_ids()
        out = self.out_edit.text().strip()
        if not ids:
            self.status.setText(tr("Select at least one layer to export."))
            return
        if not out:
            self.status.setText(tr("Choose an output .gdb file path."))
            return
        if not out.lower().endswith(".gdb"):
            out += ".gdb"
            self.out_edit.setText(out)
        if os.path.exists(out) and QMessageBox.question(
                self, APP_NAME, tr("«{f}» already exists and may hold other layers. Replace the whole file?").format(
                    f=os.path.basename(out))) != QMessageBox.StandardButton.Yes:
            return
        try:
            safe_write.refuse_loaded(os.path.abspath(out))
        except safe_write.OutputInUse as e:
            self.status.setText(str(e))
            return
        QgsSettings().setValue(_LAST_DIR, os.path.dirname(os.path.abspath(out)))

        ExportToFileGdb.last_kept = None
        self._alg = ExportToFileGdb()
        self._alg.initAlgorithm()
        self._context = QgsProcessingContext()
        self._context.setProject(QgsProject.instance())
        self._feedback = QgsProcessingFeedback()
        self._feedback.progressChanged.connect(lambda p: self.progress.setValue(int(p)))
        params = {
            ExportToFileGdb.LAYERS: ids,
            ExportToFileGdb.OUTPUT: out,
            ExportToFileGdb.SELECTED_ONLY: self.selected_only.isChecked(),
            ExportToFileGdb.PRO_32: self.pro_32.isChecked(),
        }
        self.export_btn.setEnabled(False)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.status.setText(tr("Exporting {n} layers…").format(n=len(ids)))
        self._task = QgsProcessingAlgRunnerTask(self._alg, params, self._context, self._feedback)
        self._task.executed.connect(self._on_finished)
        QgsApplication.taskManager().addTask(self._task)

    def _on_cancel(self):
        if self._task is not None and self._feedback is not None:
            self._feedback.cancel()
            self.status.setText(tr("Cancelling…"))
            return
        self.reject()

    def _on_finished(self, ok, results):
        self._task = None
        self.progress.setVisible(False)
        self.export_btn.setEnabled(True)
        rep = (results or {}).get("REPORT")
        if rep is None and ExportToFileGdb.last_kept is not None:
            ok, rep = True, ExportToFileGdb.last_kept
        self.report = rep
        if not ok or rep is None:
            msg = tr("Export was cancelled.") if (self._feedback and self._feedback.isCanceled()) else tr(
                "Export failed.")
            self.status.setText(msg)
            if self.plugin and getattr(self.plugin, "iface", None):
                self.plugin.iface.messageBar().pushWarning(APP_NAME, bar_text(msg))
            return
        self.report_tree.clear()
        for e in ([] if rep.kept_old else rep.exported):
            self.report_tree.addTopLevelItem(QTreeWidgetItem([
                e["layer"], e["table"], str(e["features"]), str(e["aliases"]), tr("Exported")]))
        for n, w in rep.skipped:
            self.report_tree.addTopLevelItem(QTreeWidgetItem([n, "", "", "", tr("Skipped: {w}").format(w=w)]))
        for n, w in rep.failed:
            self.report_tree.addTopLevelItem(QTreeWidgetItem([n, "", "", "", tr("Failed: {w}").format(w=w)]))
        self.report_tree.setVisible(True)
        summary = tr("Exported {n} layers ({f} features, {a} field aliases kept) to {p}.").format(
            n=len(rep.exported), f=rep.total_features(), a=rep.total_aliases(), p=rep.path)
        if rep.failed or rep.skipped:
            summary += " " + tr("{n} skipped or failed.").format(n=len(rep.failed) + len(rep.skipped))
        if rep.kept_old:
            summary = kept_message(rep)
        self.status.setText(summary)
        if self.plugin and getattr(self.plugin, "iface", None):
            bar = self.plugin.iface.messageBar()
            partial = rep.failed or rep.kept_old or not rep.exported
            (bar.pushWarning if partial else bar.pushSuccess)(APP_NAME, bar_text(summary))


def open_export_gdb(plugin):
    dlg = ExportGdbDialog(plugin)
    dlg.exec()
    return dlg
