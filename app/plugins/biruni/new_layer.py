"""«New Layer»: one window for a layer drawn from nothing: its name, its shape, its fields and where it is kept (the
project's GeoPackage, another one, a Shapefile, or only in memory). It stands in for the engine's three windows."""
import os

from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransformContext, QgsField, QgsProject,
                       QgsVectorFileWriter, QgsVectorLayer)
from qgis.gui import QgsProjectionSelectionWidget
from qgis.PyQt.QtCore import QMetaType, Qt
from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                                 QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout)

from . import create_layers, icons
from .charter import model as charter_model
from .i18n import tr
from .project import safe_name

SHAPES = (("Point", "Points"), ("MultiLineString", "Lines"), ("MultiPolygon", "Polygons"))
PLACES = ("project", "gpkg", "shp", "temp")
MAX_FIELDS = 200


def home_gpkg(project=None):
    """The GeoPackage of the saved map: the file of its own name beside it (made with the first layer), or ""."""
    project = project or QgsProject.instance()
    path = project.fileName()
    if not path or project.projectStorage() or not os.path.isdir(os.path.dirname(path)):
        return ""
    return os.path.splitext(path)[0] + ".gpkg"


class Refused(ValueError):
    """What the user wrote cannot be used; the text says why."""


def fields_of(spec, shapefile=False):
    """[(name, type key)] as engine fields. Raises Refused for an empty, doubled or (in a Shapefile) too long name."""
    out, seen = [], set()
    for name, key in spec:
        name = " ".join(str(name or "").split())
        if not name:
            raise Refused(tr("Every field must have a name."))
        if name.lower() in ("fid", "geom", "ogc_fid"):
            raise Refused(tr("The file keeps the name «{f}» for itself: choose another field name.").format(f=name))
        if name.lower() in seen:
            raise Refused(tr("Two fields have the same name: {f}").format(f=name))
        if shapefile and len(name.encode("utf-8")) > 10:
            raise Refused(tr("A Shapefile cuts field names after 10 letters (5 in Arabic): shorten «{f}», or choose a "
                             "GeoPackage.").format(f=name))
        seen.add(name.lower())
        kind, type_name = charter_model.TYPES.get(key, charter_model.TYPES["text"])
        text = kind == QMetaType.Type.QString
        out.append(QgsField(name, kind, type_name, 254 if text else 0, 3 if key == "decimal" else 0))
    return out


def create(name, shape, crs, spec, where="temp", path="", heights=False, project=None):
    """Make the layer, add it to the map and open it for drawing nothing yet. -> the layer. Never writes over a file."""
    project = project or QgsProject.instance()
    name = " ".join(str(name or "").split())
    if not name:
        raise Refused(tr("Write a name for the layer."))
    if where in ("gpkg", "shp") and not path:
        raise Refused(tr("Choose the file to save in."))
    fields = fields_of(spec, where == "shp")
    mem = QgsVectorLayer(shape + ("Z" if heights else ""), name, "memory")
    mem.setCrs(crs if crs is not None and crs.isValid() else QgsCoordinateReferenceSystem())
    mem.dataProvider().addAttributes(fields)
    mem.updateFields()
    layer = mem
    if where in ("project", "gpkg"):
        target = path if where == "gpkg" else home_gpkg(project)
        if not target:
            raise Refused(tr("Save the project first."))
        layer = create_layers._save_or_memory(mem, name, target, project)
    elif where == "shp":
        if not path.lower().endswith(".shp"):
            path += ".shp"
        if os.path.exists(path):
            raise Refused(tr("This file exists already. Choose another name."))
        o = QgsVectorFileWriter.SaveVectorOptions()
        o.driverName, o.fileEncoding = "ESRI Shapefile", "UTF-8"
        code, why, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsCoordinateTransformContext(), o)
        layer = QgsVectorLayer(path, name, "ogr")
        if code != QgsVectorFileWriter.WriterError.NoError or not layer.isValid():
            raise RuntimeError(why or path)
    project.addMapLayer(layer)
    return layer


class NewLayerDialog(QDialog):
    def __init__(self, plugin, where="", parent=None):
        from .ui_kit.banner import Banner
        from .ui_kit.chips import Segmented

        super().__init__(parent)
        self.plugin, self.created = plugin, None
        self.setObjectName("BiruniNewLayer")
        self.setWindowTitle(tr("New Layer"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(8)

        lay.addWidget(self._label(tr("Name"), "Section"))
        self.name = QLineEdit()
        self.name.setMaxLength(60)
        self.name.setPlaceholderText(tr("For example: Buildings"))
        self.name.textChanged.connect(self._changed)
        lay.addWidget(self.name)

        lay.addWidget(self._label(tr("What will you draw?"), "Section"))
        self.shape = Segmented()
        self.shape.set_items([(key, tr(text)) for key, text in SHAPES])
        self.shape.set_current("MultiPolygon")
        lay.addWidget(self.shape)
        self.heights = QCheckBox(tr("Keep a height (Z) with every point"))
        lay.addWidget(self.heights)

        lay.addWidget(self._label(tr("Fields"), "Section"))
        self.table = QTableWidget(0, 3)
        self.table.setObjectName("FieldsTable")
        self.table.setHorizontalHeaderLabels([tr("Name"), tr("Type"), ""])
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        head.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 180)
        self.table.setColumnWidth(2, 40)
        self.table.setMinimumHeight(150)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        row.addWidget(self._button(tr("Add a Field"), "Secondary", self._add))
        row.addStretch(1)
        lay.addLayout(row)

        lay.addWidget(self._label(tr("Where is it kept?"), "Section"))
        row = QHBoxLayout()
        self.place = QComboBox()
        gpkg = home_gpkg()
        if gpkg:
            self.place.addItem(tr("The project's GeoPackage (recommended)"), "project")
        self.place.addItem(tr("Another GeoPackage"), "gpkg")
        self.place.addItem(tr("A Shapefile"), "shp")
        self.place.addItem(tr("Temporary: lost when Biruni closes"), "temp")
        row.addWidget(self.place, 1)
        self.browse = self._button(tr("Choose a File…"), "Secondary", self._browse)
        row.addWidget(self.browse)
        lay.addLayout(row)
        self.file = self._label("", "Hint")
        lay.addWidget(self.file)
        self.path = ""

        row = QHBoxLayout()
        row.addWidget(self._label(tr("Coordinate system"), ""))
        self.crs = QgsProjectionSelectionWidget()
        self.crs.setCrs(QgsProject.instance().crs())
        row.addWidget(self.crs, 1)
        lay.addLayout(row)

        self.warn = Banner("danger", "")
        self.warn.hide()
        lay.addWidget(self.warn)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self._button(tr("Cancel"), "Secondary", self.reject))
        self.go = self._button(tr("Create the Layer"), "Primary", self._create)
        self.go.setAutoDefault(True)
        row.addWidget(self.go)
        lay.addLayout(row)

        self.refresh_theme()
        self.add_field(tr("name"), "text")
        self.add_field(tr("notes"), "text")
        i = self.place.findData({"gpkg": "project"}.get(where, where))
        self.place.setCurrentIndex(i if i >= 0 else 0)
        self.place.currentIndexChanged.connect(self._placed)
        self._placed()
        self._changed("")
        self.resize(540, 620)
        self.name.setFocus()

    @staticmethod
    def _label(text, name):
        lab = QLabel(text)
        lab.setObjectName(name)
        lab.setWordWrap(bool(name))
        return lab

    @staticmethod
    def _button(text, name, slot):
        b = QPushButton(text)
        b.setObjectName(name)
        b.setAutoDefault(False)
        b.clicked.connect(slot)
        return b

    def refresh_theme(self):
        from .ui_kit.qss import kit_qss
        from .ui_kit.tokens import tokens
        self.t = tokens(self.plugin)
        self.setStyleSheet(kit_qss(self.t, "BiruniNewLayer"))
        for r in range(self.table.rowCount()):
            self._trash(self.table.cellWidget(r, 2))

    def _trash(self, button):
        button.setIcon(icons.icon("trash", self.t["icon"], self.t["icon_disabled"], self.t["accent"]))

    # ---- fields ----------------------------------------------------------------------------------------------
    def add_field(self, name="", key="text"):
        r = self.table.rowCount()
        if r >= MAX_FIELDS:
            return
        self.table.insertRow(r)
        self.table.setItem(r, 0, QTableWidgetItem(name))
        kind = QComboBox()
        for k, label in create_layers.FIELD_TYPES:
            kind.addItem(tr(label), k)
        kind.setCurrentIndex(max(0, kind.findData(key)))
        self.table.setCellWidget(r, 1, kind)
        b = QToolButton()
        b.setObjectName("Flat")
        b.setToolTip(tr("Remove field"))
        b.setAccessibleName(tr("Remove field"))
        self._trash(b)
        b.clicked.connect(self._remove)
        self.table.setCellWidget(r, 2, b)
        self.table.setRowHeight(r, max(self.table.rowHeight(r), kind.sizeHint().height() + 6))

    def _add(self):
        self.add_field()
        r = self.table.rowCount() - 1
        self.table.setCurrentCell(r, 0)
        self.table.editItem(self.table.item(r, 0))

    def _remove(self):
        for r in range(self.table.rowCount()):
            if self.table.cellWidget(r, 2) is self.sender():
                self.table.removeRow(r)
                return

    def spec(self):
        return [((self.table.item(r, 0).text() if self.table.item(r, 0) else ""),
                 self.table.cellWidget(r, 1).currentData()) for r in range(self.table.rowCount())]

    # ---- where -----------------------------------------------------------------------------------------------
    def _placed(self, _i=0):
        where = self.place.currentData()
        self.path = ""
        self.browse.setVisible(where in ("gpkg", "shp"))
        self._show_path(home_gpkg() if where == "project" else "")

    def _show_path(self, path):
        self.file.setText("\u2066" + path.replace("\\", "\\\u200b").replace("/", "/\u200b") + "\u2069" if path else "")
        self.file.setVisible(bool(path))

    def _browse(self):
        shp = self.place.currentData() == "shp"
        base = os.path.dirname(QgsProject.instance().fileName()) or os.path.expanduser("~")
        start = os.path.join(base, (safe_name(self.name.text()) or "layer") + (".shp" if shp else ".gpkg"))
        path, _f = QFileDialog.getSaveFileName(
            self, tr("New Layer"), start, "Shapefile (*.shp)" if shp else "GeoPackage (*.gpkg)",
            options=QFileDialog.Option.DontConfirmOverwrite)      # create() never writes over a file
        if path:
            ext = ".shp" if shp else ".gpkg"
            self.path = path if path.lower().endswith(ext) else path + ext
            self._show_path(self.path)

    # ---- create ----------------------------------------------------------------------------------------------
    def _changed(self, _text):
        self.go.setEnabled(bool(self.name.text().strip()))

    def _create(self):
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            self.created = create(self.name.text(), self.shape.current(), self.crs.crs(), self.spec(),
                                  self.place.currentData(), self.path, self.heights.isChecked())
        except Refused as e:
            self.warn.set_text(str(e))
            self.warn.show()
            return
        except Exception as e:  # noqa: BLE001
            self.warn.set_text(tr("The layer could not be created: {e}").format(e=e))
            self.warn.show()
            return
        finally:
            self.unsetCursor()
        self.accept()


def open_ui(plugin, where=""):
    dlg = NewLayerDialog(plugin, where, plugin.iface.mainWindow())
    if dlg.exec() and dlg.created is not None:
        plugin.iface.setActiveLayer(dlg.created)
        plugin.iface.messageBar().pushSuccess("Biruni", tr("The layer «{n}» is ready: start editing to draw in it.").format(
            n=dlg.created.name()))
    dlg.deleteLater()
    return dlg.created
