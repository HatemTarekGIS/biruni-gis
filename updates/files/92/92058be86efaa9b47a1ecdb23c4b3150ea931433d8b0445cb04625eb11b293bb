"""Create tools for the Data > Create group:

* Empty copy of a layer (fields, aliases, value lists, constraints, style, no rows)
* New table without geometry (into the project GeoPackage or a chosen file)
* New layer from a Data Charter template (.charter.json or a project layer's charter)
* New project GeoPackage
"""
import datetime as dt
import os

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsFieldConstraints, QgsProject,
                       QgsSettings, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType, Qt
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                                 QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton, QSpinBox,
                                 QTableWidget, QTableWidgetItem, QVBoxLayout)
from qgis.PyQt.QtXml import QDomDocument

from . import crs_ui, project as bp, project_package as pkg, theme, widgets
from .charter import apply as charter_apply, model as charter_model, travel as charter_travel
from .i18n import tr
from .version import APP_NAME, VERSION
from .safe_text import bar_text

_LAST_DIR = "biruni/create-last-dir"

FIELD_TYPES = [
    ("text", "Text"),
    ("integer", "Integer"),
    ("big", "Whole number (64-bit)"),
    ("decimal", "Decimal number"),
    ("date", "Date"),
    ("datetime", "Date and time"),
    ("boolean", "Yes / No"),
]

GEOM_TYPES = [
    ("Polygon", "Polygon"),
    ("LineString", "Line"),
    ("Point", "Point"),
    ("MultiPolygon", "Multi-polygon"),
    ("MultiLineString", "Multi-line"),
    ("MultiPoint", "Multi-point"),
    ("None", "No geometry (table)"),
]


def _tokens(plugin=None):
    tm = getattr(plugin, "theme", None) if plugin is not None else None
    if tm is not None and hasattr(tm, "tokens"):
        return tm.tokens()
    mode = QgsSettings().value(theme.SETTING, "system")
    return theme.TOKENS["dark" if (mode == "dark" or (mode == "system" and theme.system_is_dark())) else "light"]


def _save_or_memory(mem, name, gpkg, project):
    """Write ``mem`` into ``gpkg`` (when given) and open it as an OGR layer; else return ``mem``."""
    if not gpkg:
        return mem
    gpkg = os.path.abspath(gpkg)
    if not gpkg.lower().endswith(".gpkg"):
        gpkg += ".gpkg"
    os.makedirs(os.path.dirname(gpkg), exist_ok=True)
    table = pkg.write_layer_to_gpkg(mem, gpkg)
    out = QgsVectorLayer(f"{gpkg}|layername={table}", name, "ogr")
    if not out.isValid():
        raise RuntimeError(tr("The new layer could not be opened from {p}.").format(p=gpkg))
    return out


# ---- 1. Empty copy of a layer ---------------------------------------------------------------------------
def create_empty_copy(source_layer, name="", gpkg=None, project=None, add_to_project=True):
    """Create a 0-row copy of ``source_layer`` keeping fields, aliases, value lists, constraints, charter and style."""
    if not isinstance(source_layer, QgsVectorLayer) or not source_layer.isValid():
        raise ValueError(tr("Choose a valid vector layer first."))
    project = project or QgsProject.instance()
    out_name = (name or "").strip() or tr("{name} (empty copy)").format(name=source_layer.name())
    target_gpkg = gpkg if gpkg is not None else bp.project_gpkg(project)

    if source_layer.isSpatial():
        gstr = QgsWkbTypes.displayString(source_layer.wkbType()) or "Polygon"
        crs = source_layer.crs()
        uri = f"{gstr}?crs={crs.authid() or 'EPSG:4326'}"
    else:
        crs = QgsCoordinateReferenceSystem()
        uri = "None"
    mem = QgsVectorLayer(uri, out_name, "memory")
    if source_layer.isSpatial() and crs.isValid() and not crs.authid():
        mem.setCrs(crs)

    pk_idx = set(source_layer.primaryKeyAttributes())
    fields_to_add = []
    for i, fld in enumerate(source_layer.fields()):
        if source_layer.fields().fieldOrigin(i) == Qgis.FieldOrigin.Expression:
            continue        # a virtual field stays virtual: added to the copy below, not stored
        # GeoPackage automatically creates an integer primary key 'fid'; skip source fid to avoid collisions.
        if target_gpkg and fld.name().lower() == "fid" and (i in pk_idx or fld.type() in (
                QMetaType.Type.LongLong, QMetaType.Type.Int)):
            continue
        fields_to_add.append(QgsField(fld))
    if fields_to_add:
        mem.dataProvider().addAttributes(fields_to_add)
        mem.updateFields()

    out = _save_or_memory(mem, out_name, target_gpkg, project)
    for i, fld in enumerate(source_layer.fields()):
        if source_layer.fields().fieldOrigin(i) == Qgis.FieldOrigin.Expression:
            out.addExpressionField(source_layer.expressionField(i), QgsField(fld))

    # Copy style (symbology, labels, form layout, diagrams) via QGIS named style XML
    style_doc = QDomDocument()
    err = ""
    source_layer.exportNamedStyle(style_doc)
    out.importNamedStyle(style_doc)

    # Copy per-field metadata matched by name (survives GPKG fid insertion)
    dst_fields = out.fields()
    for src_i, src_fld in enumerate(source_layer.fields()):
        dst_i = dst_fields.indexOf(src_fld.name())
        if dst_i < 0:
            continue
        alias = source_layer.attributeAlias(src_i)
        if alias:
            out.setFieldAlias(dst_i, alias)
        setup = source_layer.editorWidgetSetup(src_i)
        if setup and setup.type():
            out.setEditorWidgetSetup(dst_i, setup)
        dval = source_layer.defaultValueDefinition(src_i)
        if dval and dval.isValid():
            out.setDefaultValueDefinition(dst_i, dval)
        c = source_layer.fieldConstraints(src_i)
        for flag in (QgsFieldConstraints.Constraint.ConstraintNotNull,
                     QgsFieldConstraints.Constraint.ConstraintUnique,
                     QgsFieldConstraints.Constraint.ConstraintExpression):
            if c & flag:
                strength = source_layer.fieldConstraintsAndStrength(src_i).get(
                    flag, QgsFieldConstraints.ConstraintStrength.ConstraintStrengthHard)
                out.setFieldConstraint(dst_i, flag, strength)
        expr = source_layer.constraintExpression(src_i)
        if expr:
            out.setConstraintExpression(dst_i, expr, source_layer.constraintDescription(src_i))

    # Preserve Data Charter property if present
    charter_raw = source_layer.customProperty(charter_model.PROP, "")
    if charter_raw:
        out.setCustomProperty(charter_model.PROP, charter_raw)

    if add_to_project:
        project.addMapLayer(out)
    return out


# ---- 2. New table without geometry ----------------------------------------------------------------------
def create_table(name, fields, gpkg=None, project=None, add_to_project=True):
    """Create a geometryless attribute table with ``fields`` = [(name, type_key, length)]."""
    name = (name or "").strip()
    if not name:
        raise ValueError(tr("Enter a name for the new table."))
    if not fields:
        raise ValueError(tr("Add at least one field."))
    seen = set()
    qfields = []
    for entry in fields:
        fname = (entry[0] or "").strip()
        tkey = entry[1] if len(entry) > 1 else "text"
        length = int(entry[2]) if len(entry) > 2 and entry[2] else 0
        if not fname:
            raise ValueError(tr("Every field must have a name."))
        if fname.lower() in seen:
            raise ValueError(tr("Two fields have the same name: {f}").format(f=fname))
        seen.add(fname.lower())
        qt, tname = charter_model.TYPES.get(tkey, charter_model.TYPES["text"])
        if qt == QMetaType.Type.QString and length <= 0:
            length = 254
        prec = 3 if tkey == "decimal" else 0
        qfields.append(QgsField(fname, qt, tname, length, prec))

    project = project or QgsProject.instance()
    target_gpkg = gpkg if gpkg is not None else bp.project_gpkg(project)
    mem = QgsVectorLayer("None", name, "memory")
    mem.dataProvider().addAttributes(qfields)
    mem.updateFields()
    out = _save_or_memory(mem, name, target_gpkg, project)
    if add_to_project:
        project.addMapLayer(out)
    return out


# ---- 3. New layer from a Data Charter template ----------------------------------------------------------
def create_from_charter(source, name="", geom_type="Polygon", crs=None, gpkg=None, lists=None,
                        project=None, add_to_project=True):
    """Create an empty layer from a Data Charter template (.charter.json path, charter dict, or a chartered layer)."""
    project = project or QgsProject.instance()
    incoming_lists = dict(lists or {})
    default_name = ""
    if isinstance(source, str):
        if not os.path.isfile(source):
            raise ValueError(tr("The charter file was not found: {p}").format(p=source))
        try:
            charter, file_lists, default_name = charter_travel.read_charter_file(source)
        except (OSError, ValueError) as e:
            raise ValueError(tr("This file is not a valid Data Charter template: {e}").format(e=e)) from e
        incoming_lists.update(file_lists)
    elif isinstance(source, QgsVectorLayer):
        charter = charter_model.stored_charter(source)
        if not charter:
            raise ValueError(tr("The selected layer does not have a Data Charter."))
        default_name = source.name()
        incoming_lists.update(charter_model.project_lists(project))
    elif isinstance(source, dict):
        charter = charter_model.clean_charter(source)
    else:
        raise ValueError(tr("Choose a Data Charter template file or a chartered layer."))

    if not charter.get("fields"):
        raise ValueError(tr("The Data Charter template contains no fields."))

    out_name = (name or "").strip() or default_name or tr("New layer")
    target_gpkg = gpkg if gpkg is not None else bp.project_gpkg(project)
    gkey = geom_type if geom_type in dict(GEOM_TYPES) else "Polygon"

    if gkey == "None":
        uri = "None"
        use_crs = QgsCoordinateReferenceSystem()
    else:
        use_crs = crs if isinstance(crs, QgsCoordinateReferenceSystem) and crs.isValid() else (
            project.crs() if project.crs().isValid() else QgsCoordinateReferenceSystem("EPSG:4326"))
        uri = f"{gkey}?crs={use_crs.authid() or 'EPSG:4326'}"

    mem = QgsVectorLayer(uri, out_name, "memory")
    if gkey != "None" and use_crs.isValid() and not use_crs.authid():
        mem.setCrs(use_crs)

    qfields = []
    seen = set()
    for spec in charter["fields"]:
        fname = (spec.get("name") or "").strip()
        if not fname or fname.lower() in seen:
            continue
        if target_gpkg and fname.lower() == "fid":
            continue
        seen.add(fname.lower())
        tkey = spec.get("type") or "text"
        qt, tname = charter_model.TYPES.get(tkey, charter_model.TYPES["text"])
        length = int(spec.get("length") or (254 if qt == QMetaType.Type.QString else 0))
        prec = 3 if tkey == "decimal" else 0
        qfields.append(QgsField(fname, qt, tname, length, prec))
    if qfields:
        mem.dataProvider().addAttributes(qfields)
        mem.updateFields()

    out = _save_or_memory(mem, out_name, target_gpkg, project)

    # Merge value lists into the project and apply the charter configuration
    merged_lists, renamed = charter_travel.merge_lists(incoming_lists, charter_model.project_lists(project))
    if renamed:
        for spec in charter["fields"]:
            if spec.get("list") in renamed:
                spec["list"] = renamed[spec["list"]]
    charter_model.save_project_lists(merged_lists, project)
    if add_to_project:
        project.addMapLayer(out)
    charter_apply.apply_config(out, charter, merged_lists, project=project)
    return out


# ---- 4. New project GeoPackage --------------------------------------------------------------------------
def create_project_gpkg(path, project_name=""):
    """Create a fresh, valid GeoPackage database at ``path`` without overwriting an existing file."""
    path = (path or "").strip()
    if not path:
        raise ValueError(tr("Choose where to save the new GeoPackage."))
    if not path.lower().endswith(".gpkg"):
        path += ".gpkg"
    path = os.path.abspath(path)
    if os.path.exists(path):
        raise FileExistsError(tr("A file already exists at {p}.").format(p=path))
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    stem = project_name.strip() or os.path.splitext(os.path.basename(path))[0]
    info = QgsVectorLayer("None?field=key:string&field=value:string", "biruni_project", "memory")
    feats = []
    for k, v in (("name", stem), ("created_by", f"{APP_NAME} {VERSION}"),
                 ("created_at", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))):
        f = QgsFeature(info.fields())
        f.setAttributes([k, v])
        feats.append(f)
    info.dataProvider().addFeatures(feats)
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = "biruni_project"
    opts.fileEncoding = "UTF-8"
    err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(
        info, path, QgsProject.instance().transformContext(), opts)
    if err != QgsVectorFileWriter.WriterError.NoError:
        raise RuntimeError(msg or tr("Could not create the GeoPackage."))
    return path


# ---- UI dialogs -----------------------------------------------------------------------------------------
def _default_gpkg_path(project=None):
    return bp.project_gpkg(project) or ""


def _browse_gpkg(parent, current=""):
    start = current or QgsSettings().value(_LAST_DIR, bp.project_folder() or os.path.expanduser("~"))
    path, _ = QFileDialog.getSaveFileName(parent, tr("Choose GeoPackage"), start, "GeoPackage (*.gpkg)",
                                          options=QFileDialog.Option.DontConfirmOverwrite)
    if path:
        if not path.lower().endswith(".gpkg"):
            path += ".gpkg"
        QgsSettings().setValue(_LAST_DIR, os.path.dirname(path))
    return path


class EmptyCopyDialog(QDialog):
    """Create an empty copy of an existing vector layer (fields, aliases, value lists, style, 0 rows)."""

    def __init__(self, plugin=None, parent=None):
        win = parent or (plugin.iface.mainWindow() if plugin and getattr(plugin, "iface", None) else None)
        super().__init__(win)
        self.plugin = plugin
        self.created = None
        self.setObjectName("BiruniEmptyCopy")
        self.setWindowTitle(tr("Empty Copy of Layer"))
        self.setMinimumWidth(520)

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(10)
        v.addWidget(widgets.title(tr("Empty Copy of Layer")))
        v.addWidget(widgets.hint(tr(
            "Creates a new empty layer with the same fields, aliases, value lists, constraints and style — without "
            "copying any rows.")))

        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.source = QComboBox()
        active = plugin.iface.activeLayer() if plugin and getattr(plugin, "iface", None) else None
        active_idx = 0
        for lyr in QgsProject.instance().mapLayers().values():
            if isinstance(lyr, QgsVectorLayer) and lyr.isValid():
                if lyr is active:
                    active_idx = self.source.count()
                self.source.addItem(lyr.name(), lyr)
        if self.source.count():
            self.source.setCurrentIndex(active_idx)
        self.source.currentIndexChanged.connect(self._sync_name)
        form.addRow(tr("Source layer"), self.source)

        self.name_edit = QLineEdit()
        form.addRow(tr("New layer name"), self.name_edit)

        gpkg_row = QHBoxLayout()
        self.gpkg_edit = QLineEdit(_default_gpkg_path())
        self.gpkg_edit.setPlaceholderText(tr("Leave empty for a temporary layer, or choose a GeoPackage…"))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse)
        gpkg_row.addWidget(self.gpkg_edit, 1)
        gpkg_row.addWidget(browse)
        form.addRow(tr("Save in GeoPackage"), gpkg_row)
        v.addLayout(form)

        bb = QDialogButtonBox()
        self.ok = bb.addButton(tr("Create"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setObjectName("Primary")
        bb.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self._run)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

        self._sync_name()
        self.ok.setEnabled(self.source.count() > 0)
        self.refresh_theme()

    def refresh_theme(self):
        self.setStyleSheet(widgets.panel_qss(_tokens(self.plugin), "BiruniEmptyCopy"))
        widgets.rtl_labels(self)

    def _sync_name(self):
        lyr = self.source.currentData()
        if lyr is not None:
            self.name_edit.setText(tr("{name} (empty copy)").format(name=lyr.name()))

    def _browse(self):
        p = _browse_gpkg(self, self.gpkg_edit.text().strip())
        if p:
            self.gpkg_edit.setText(p)

    def _run(self):
        lyr = self.source.currentData()
        try:
            self.created = create_empty_copy(lyr, self.name_edit.text().strip(),
                                             gpkg=self.gpkg_edit.text().strip() or "")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        if self.plugin and getattr(self.plugin, "iface", None):
            self.plugin.iface.messageBar().pushSuccess(
                APP_NAME, bar_text(tr("Empty copy “{n}” created.").format(n=self.created.name())))
        self.accept()


class NewTableDialog(QDialog):
    """Create a new attribute table without geometry."""

    def __init__(self, plugin=None, parent=None):
        win = parent or (plugin.iface.mainWindow() if plugin and getattr(plugin, "iface", None) else None)
        super().__init__(win)
        self.plugin = plugin
        self.created = None
        self.setObjectName("BiruniNewTable")
        self.setWindowTitle(tr("New Table (No Geometry)"))
        self.resize(560, 460)

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(10)
        v.addWidget(widgets.title(tr("New Table (No Geometry)")))
        v.addWidget(widgets.hint(tr("Creates an attribute table with no map geometry, ready for joins or lookup lists.")))

        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.name_edit = QLineEdit(tr("new_table"))
        form.addRow(tr("Table name"), self.name_edit)
        gpkg_row = QHBoxLayout()
        self.gpkg_edit = QLineEdit(_default_gpkg_path())
        self.gpkg_edit.setPlaceholderText(tr("Leave empty for a temporary table, or choose a GeoPackage…"))
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse)
        gpkg_row.addWidget(self.gpkg_edit, 1)
        gpkg_row.addWidget(browse)
        form.addRow(tr("Save in GeoPackage"), gpkg_row)
        v.addLayout(form)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([tr("Field name"), tr("Type"), tr("Length")])
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        v.addWidget(self.table, 1)

        trow = QHBoxLayout()
        add_btn = QPushButton(tr("Add field"))
        add_btn.clicked.connect(lambda: self.add_field_row("", "text", 100))
        rem_btn = QPushButton(tr("Remove field"))
        rem_btn.clicked.connect(self._remove_field_row)
        trow.addWidget(add_btn)
        trow.addWidget(rem_btn)
        trow.addStretch(1)
        v.addLayout(trow)

        bb = QDialogButtonBox()
        self.ok = bb.addButton(tr("Create"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setObjectName("Primary")
        bb.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self._run)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

        self.add_field_row("name", "text", 120)
        self.add_field_row("notes", "text", 254)
        self.refresh_theme()

    def refresh_theme(self):
        self.setStyleSheet(widgets.panel_qss(_tokens(self.plugin), "BiruniNewTable"))
        widgets.rtl_labels(self)

    def add_field_row(self, name="", tkey="text", length=100):
        r = self.table.rowCount()
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(name))
        combo = QComboBox()
        for key, label in FIELD_TYPES:
            combo.addItem(tr(label), key)
        idx = combo.findData(tkey)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        self.table.setCellWidget(r, 1, combo)
        spin = QSpinBox()
        spin.setRange(0, 10000)
        spin.setValue(int(length or 0))
        self.table.setCellWidget(r, 2, spin)

    def _remove_field_row(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)

    def _browse(self):
        p = _browse_gpkg(self, self.gpkg_edit.text().strip())
        if p:
            self.gpkg_edit.setText(p)

    def fields_spec(self):
        out = []
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            fname = it.text().strip() if it else ""
            combo = self.table.cellWidget(r, 1)
            spin = self.table.cellWidget(r, 2)
            out.append((fname, combo.currentData() if combo else "text", spin.value() if spin else 0))
        return out

    def _run(self):
        try:
            self.created = create_table(self.name_edit.text().strip(), self.fields_spec(),
                                        gpkg=self.gpkg_edit.text().strip() or "")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        if self.plugin and getattr(self.plugin, "iface", None):
            self.plugin.iface.messageBar().pushSuccess(
                APP_NAME, bar_text(tr("Table “{n}” created.").format(n=self.created.name())))
        self.accept()


class FromCharterDialog(QDialog):
    """Create a new layer from a Data Charter template (.charter.json or a project layer)."""

    def __init__(self, plugin=None, parent=None):
        win = parent or (plugin.iface.mainWindow() if plugin and getattr(plugin, "iface", None) else None)
        super().__init__(win)
        self.plugin = plugin
        self.created = None
        self.setObjectName("BiruniFromCharter")
        self.setWindowTitle(tr("New Layer from Data Charter"))
        self.setMinimumWidth(580)

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(10)
        v.addWidget(widgets.title(tr("New Layer from Data Charter")))
        v.addWidget(widgets.hint(tr(
            "Creates a new layer with every field, alias, value list, rule and kind symbol defined in a Data "
            "Charter template.")))

        card, cl = widgets.card(v)
        self.use_file = QRadioButton(tr("From a charter template file (.charter.json)"))
        self.use_layer = QRadioButton(tr("From a layer in this project that has a charter"))
        self.use_file.setChecked(True)
        self.use_file.toggled.connect(self._toggle_source)
        cl.addWidget(self.use_file)

        frow = QHBoxLayout()
        self.file_edit = QLineEdit()
        self.file_edit.setPlaceholderText(tr("Choose a .charter.json file…"))
        self.file_edit.textChanged.connect(self._preview)
        self.file_btn = QPushButton(tr("Browse…"))
        self.file_btn.clicked.connect(self._browse_charter)
        frow.addWidget(self.file_edit, 1)
        frow.addWidget(self.file_btn)
        cl.addLayout(frow)

        cl.addWidget(self.use_layer)
        self.layer_combo = QComboBox()
        for lyr in charter_model.charter_layers():
            self.layer_combo.addItem(lyr.name(), lyr)
        self.layer_combo.currentIndexChanged.connect(self._preview)
        cl.addWidget(self.layer_combo)
        if self.layer_combo.count() == 0:
            self.use_layer.setEnabled(False)

        self.info = QLabel()
        self.info.setObjectName("Hint")
        self.info.setWordWrap(True)
        cl.addWidget(self.info)

        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.name_edit = QLineEdit()
        form.addRow(tr("Layer name"), self.name_edit)
        self.geom_combo = QComboBox()
        for key, label in GEOM_TYPES:
            self.geom_combo.addItem(tr(label), key)
        self.geom_combo.currentIndexChanged.connect(self._sync_crs_enabled)
        form.addRow(tr("Geometry type"), self.geom_combo)
        self.crs_widget = crs_ui.field()
        prj_crs = QgsProject.instance().crs()
        self.crs_widget.setCrs(prj_crs if prj_crs.isValid() else QgsCoordinateReferenceSystem("EPSG:4326"))
        form.addRow(tr("Coordinate system"), self.crs_widget)
        gpkg_row = QHBoxLayout()
        self.gpkg_edit = QLineEdit(_default_gpkg_path())
        self.gpkg_edit.setPlaceholderText(tr("Leave empty for a temporary layer, or choose a GeoPackage…"))
        gb = QPushButton(tr("Browse…"))
        gb.clicked.connect(self._browse_gpkg)
        gpkg_row.addWidget(self.gpkg_edit, 1)
        gpkg_row.addWidget(gb)
        form.addRow(tr("Save in GeoPackage"), gpkg_row)
        v.addLayout(form)

        bb = QDialogButtonBox()
        self.ok = bb.addButton(tr("Create"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setObjectName("Primary")
        bb.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self._run)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

        self._toggle_source()
        self.refresh_theme()

    def refresh_theme(self):
        self.setStyleSheet(widgets.panel_qss(_tokens(self.plugin), "BiruniFromCharter"))
        widgets.rtl_labels(self)

    def _toggle_source(self):
        is_file = self.use_file.isChecked()
        self.file_edit.setEnabled(is_file)
        self.file_btn.setEnabled(is_file)
        self.layer_combo.setEnabled(not is_file and self.layer_combo.count() > 0)
        self._preview()

    def _sync_crs_enabled(self):
        self.crs_widget.setEnabled(self.geom_combo.currentData() != "None")

    def _browse_charter(self):
        start = QgsSettings().value(_LAST_DIR, bp.project_folder() or os.path.expanduser("~"))
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Choose Data Charter Template"), start, tr("Data Charter (*.charter.json *.json)"))
        if path:
            QgsSettings().setValue(_LAST_DIR, os.path.dirname(path))
            self.file_edit.setText(os.path.normpath(path))

    def _browse_gpkg(self):
        p = _browse_gpkg(self, self.gpkg_edit.text().strip())
        if p:
            self.gpkg_edit.setText(p)

    def _preview(self):
        try:
            if self.use_file.isChecked():
                p = self.file_edit.text().strip()
                if not p or not os.path.isfile(p):
                    self.info.setText(tr("Choose a Data Charter template file."))
                    self.ok.setEnabled(False)
                    return
                c, lsts, src_name = charter_travel.read_charter_file(p)
                if not self.name_edit.text().strip() and src_name:
                    self.name_edit.setText(src_name)
            else:
                lyr = self.layer_combo.currentData()
                if lyr is None:
                    self.ok.setEnabled(False)
                    return
                c = charter_model.stored_charter(lyr)
                lsts = charter_model.project_lists()
                if not self.name_edit.text().strip():
                    self.name_edit.setText(lyr.name())
            self.info.setText(tr("{f} fields, {l} value lists, {k} kinds, {r} rules.").format(
                f=len(c["fields"]), l=len(lsts), k=len(c["kinds"]), r=len(c["rules"])))
            self.ok.setEnabled(bool(c["fields"]))
        except Exception as e:  # noqa: BLE001
            self.info.setText(str(e))
            self.ok.setEnabled(False)

    def _run(self):
        src = self.file_edit.text().strip() if self.use_file.isChecked() else self.layer_combo.currentData()
        try:
            self.created = create_from_charter(
                src, name=self.name_edit.text().strip(), geom_type=self.geom_combo.currentData(),
                crs=self.crs_widget.crs(), gpkg=self.gpkg_edit.text().strip() or "")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        if self.plugin and getattr(self.plugin, "iface", None):
            self.plugin.iface.messageBar().pushSuccess(
                APP_NAME, bar_text(tr("Layer “{n}” created from Data Charter.").format(n=self.created.name())))
        self.accept()


class NewProjectGpkgDialog(QDialog):
    """Create a new GeoPackage database for the project."""

    def __init__(self, plugin=None, parent=None):
        win = parent or (plugin.iface.mainWindow() if plugin and getattr(plugin, "iface", None) else None)
        super().__init__(win)
        self.plugin = plugin
        self.created_path = None
        self.setObjectName("BiruniNewGpkg")
        self.setWindowTitle(tr("New Project GeoPackage"))
        self.setMinimumWidth(520)

        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 12)
        v.setSpacing(10)
        v.addWidget(widgets.title(tr("New Project GeoPackage")))
        v.addWidget(widgets.hint(tr(
            "Creates a fresh GeoPackage (.gpkg) file ready to hold layers, tables, styles and value lists.")))

        form = QFormLayout()
        form.setHorizontalSpacing(12)
        folder = bp.project_folder()
        default_dir = os.path.join(folder, "data") if folder else (
            QgsSettings().value(_LAST_DIR, os.path.expanduser("~")) or os.path.expanduser("~"))
        self.name_edit = QLineEdit("project_data")
        form.addRow(tr("File name"), self.name_edit)
        frow = QHBoxLayout()
        self.folder_edit = QLineEdit(os.path.normpath(default_dir))
        self.folder_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse)
        frow.addWidget(self.folder_edit, 1)
        frow.addWidget(browse)
        form.addRow(tr("Folder"), frow)
        v.addLayout(form)

        self.preview = QLabel()
        self.preview.setObjectName("Hint")
        self.preview.setWordWrap(True)
        v.addWidget(self.preview)

        bb = QDialogButtonBox()
        self.ok = bb.addButton(tr("Create GeoPackage"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok.setObjectName("Primary")
        bb.addButton(tr("Cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self._run)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

        self.name_edit.textChanged.connect(self._update)
        self.folder_edit.textChanged.connect(self._update)
        self._update()
        self.refresh_theme()

    def refresh_theme(self):
        self.setStyleSheet(widgets.panel_qss(_tokens(self.plugin), "BiruniNewGpkg"))
        widgets.rtl_labels(self)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, tr("Choose folder"), self.folder_edit.text().strip())
        if d:
            self.folder_edit.setText(os.path.normpath(d))
            QgsSettings().setValue(_LAST_DIR, os.path.normpath(d))

    def target_path(self):
        name = bp.safe_name(self.name_edit.text().strip())
        folder = self.folder_edit.text().strip()
        if not name or not folder:
            return ""
        if not name.lower().endswith(".gpkg"):
            name += ".gpkg"
        return os.path.join(folder, name)

    def _update(self):
        p = self.target_path()
        exists = bool(p and os.path.exists(p))
        self.ok.setEnabled(bool(p) and not exists)
        if not p:
            self.preview.setText(tr("Enter a file name and choose a folder."))
        elif exists:
            self.preview.setText(tr("A file with this name already exists here: choose another name."))
        else:
            self.preview.setText(tr("Will create: {p}").format(p=p))

    def _run(self):
        try:
            self.created_path = create_project_gpkg(self.target_path(), self.name_edit.text().strip())
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        if self.plugin and getattr(self.plugin, "iface", None):
            self.plugin.iface.messageBar().pushSuccess(
                APP_NAME, bar_text(tr("GeoPackage created: {p}").format(p=self.created_path)))
        self.accept()


# ---- command entry points -------------------------------------------------------------------------------
def open_empty_copy(plugin):
    dlg = EmptyCopyDialog(plugin)
    dlg.exec()
    return dlg


def open_new_table(plugin):
    dlg = NewTableDialog(plugin)
    dlg.exec()
    return dlg


def open_from_charter(plugin):
    dlg = FromCharterDialog(plugin)
    dlg.exec()
    return dlg


def open_new_project_gpkg(plugin):
    dlg = NewProjectGpkgDialog(plugin)
    dlg.exec()
    return dlg
