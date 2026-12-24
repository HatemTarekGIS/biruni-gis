"""Small pieces shared by the sharing dialogs."""
import os

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QAbstractItemView, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, \
    QPushButton, QTreeWidget, QTreeWidgetItem, QWidget

from ..i18n import tr
from ..project import project_folder, safe_name


def project_name():
    prj = QgsProject.instance()
    return prj.title() or os.path.splitext(os.path.basename(prj.fileName()))[0] or tr("Map")


def exports_dir():
    folder = project_folder()
    if folder:
        return os.path.join(folder, "exports")
    return os.path.join(os.path.expanduser("~"), "Documents")


def default_path(name, ext):
    return os.path.join(exports_dir(), (safe_name(name) or "map") + ext)


class LayerPicker(QListWidget):
    """Vector layers of the project in map order (top first), checkable;
    layers visible on the map start checked."""

    def __init__(self, parent=None, spatial_only=True):
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setMinimumHeight(140)
        root = QgsProject.instance().layerTreeRoot()
        for lyr in root.layerOrder():
            if not isinstance(lyr, QgsVectorLayer) or (spatial_only and not lyr.isSpatial()):
                continue
            node = root.findLayer(lyr.id())
            it = QListWidgetItem(lyr.name())
            it.setData(Qt.ItemDataRole.UserRole, lyr.id())
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if node is None or node.isVisible() else Qt.CheckState.Unchecked)
            self.addItem(it)

    def selected_layers(self):
        prj = QgsProject.instance()
        out = []
        for i in range(self.count()):
            it = self.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                lyr = prj.mapLayer(it.data(Qt.ItemDataRole.UserRole))
                if lyr is not None:
                    out.append(lyr)
        return out


class LayerColumns(QTreeWidget):
    """Vector layers of the project in map order, each with the columns that leave the office. Columns that look
    personal (an owner, a phone number, an identity number...) are not chosen until the user chooses them."""

    changed = pyqtSignal()
    ID, PERSONAL = Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1

    def __init__(self, parent=None, checked=None):
        """checked: the ids of the layers chosen at first; default the visible ones"""
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setMinimumHeight(170)
        on, off = Qt.CheckState.Checked, Qt.CheckState.Unchecked
        root = QgsProject.instance().layerTreeRoot()
        for lyr in root.layerOrder():
            if not isinstance(lyr, QgsVectorLayer) or not lyr.isValid() or not lyr.isSpatial():
                continue
            node = root.findLayer(lyr.id())
            it = QTreeWidgetItem([lyr.name()])
            it.setData(0, self.ID, lyr.id())
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            shown = lyr.id() in checked if checked is not None else node is None or node.isVisible()
            it.setCheckState(0, on if shown else off)
            self.addTopLevelItem(it)
            if shown:
                self._columns(it)
        if self.topLevelItemCount() == 1:
            self.topLevelItem(0).setExpanded(True)
        self.itemExpanded.connect(self._columns)
        self.itemChanged.connect(self._item_changed)

    def _columns(self, it):
        """The columns of a layer, read when the layer is chosen or opened (it looks at some of its values)."""
        if it.parent() is not None or it.childCount():
            return
        from ..pubmap.build import fields_of

        lyr = QgsProject.instance().mapLayer(it.data(0, self.ID))
        self.blockSignals(True)
        try:
            for f in fields_of(lyr) if lyr is not None else ():
                note = tr("marked personal") if f["locked"] else tr("may hold personal data")
                ch = QTreeWidgetItem([f["title"] + ("  (" + note + ")" if f["personal"] else "")])
                ch.setData(0, self.ID, f["name"])
                ch.setData(0, self.PERSONAL, f["personal"])
                ch.setFlags(ch.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                ch.setCheckState(0, Qt.CheckState.Unchecked if f["personal"] else Qt.CheckState.Checked)
                ch.setDisabled(f["locked"])      # the user marked it: it never leaves
                it.addChild(ch)
        finally:
            self.blockSignals(False)
        if not it.childCount():
            it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)

    def _item_changed(self, it, _column):
        if it.checkState(0) == Qt.CheckState.Checked:
            self._columns(it)
        self.changed.emit()

    def _chosen(self):
        for i in range(self.topLevelItemCount()):
            it = self.topLevelItem(i)
            lyr = QgsProject.instance().mapLayer(it.data(0, self.ID))
            if it.checkState(0) == Qt.CheckState.Checked and lyr is not None:
                yield lyr, [it.child(k) for k in range(it.childCount())]

    def selected_layers(self):
        return [lyr for lyr, _cols in self._chosen()]

    def fields(self):
        """{layer id: [columns to publish]}"""
        return {lyr.id(): [c.data(0, self.ID) for c in cols if c.checkState(0) == Qt.CheckState.Checked]
                for lyr, cols in self._chosen()}

    def hidden(self):
        """{layer id: [columns to leave out]}: also those the form hides"""
        keep = self.fields()
        return {lyr.id(): [n for n in lyr.fields().names() if n not in keep[lyr.id()]] for lyr, _cols in self._chosen()}

    def personal(self):
        """How many of the chosen columns look personal."""
        return sum(bool(c.data(0, self.PERSONAL)) for _lyr, cols in self._chosen() for c in cols
                   if c.checkState(0) == Qt.CheckState.Checked)


class ColumnsWarning(QLabel):
    """Below a LayerColumns: says when columns that look personal are about to be published."""

    def __init__(self, picker, color):
        super().__init__()
        self.picker = picker
        self.setWordWrap(True)
        self.setStyleSheet(f"color: {color};")
        picker.changed.connect(self.look)
        self.look()

    def look(self):
        n = self.picker.personal()
        self.setText(tr("Columns chosen that may hold personal data: {n}. Publish them only if you may.").format(n=n)
                     if n else "")
        self.setVisible(bool(n))


class PathEdit(QWidget):
    """A path line edit with a Browse… button (save file or pick a folder)."""

    def __init__(self, path, file_filter=None, folder=False, parent=None):
        super().__init__(parent)
        self.file_filter = file_filter
        self.folder = folder
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.edit = QLineEdit(path)
        browse = QPushButton(tr("Browse…"))
        browse.clicked.connect(self._browse)
        row.addWidget(self.edit, 1)
        row.addWidget(browse)

    def _browse(self):
        if self.folder:
            p = QFileDialog.getExistingDirectory(self, tr("Location"), self.edit.text())
        else:
            p, _ = QFileDialog.getSaveFileName(self, tr("Save as"), self.edit.text(), self.file_filter or "")
        if p:
            self.edit.setText(os.path.normpath(p))

    def path(self):
        return self.edit.text().strip()
