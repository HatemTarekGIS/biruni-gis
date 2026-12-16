"""What comes after a selection: the buttons that use it, saved conditions, the expression text. Also the plain
functions behind those buttons (zoom, table, save as a layer)."""
import os

from qgis.core import QgsProject, QgsVectorFileWriter
from qgis.PyQt.QtCore import QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontMetrics, QPainter
from qgis.PyQt.QtWidgets import (QAbstractButton, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit as _Plain, QPushButton,
                                 QVBoxLayout, QWidget)

from ..i18n import tr
from ..ui_kit import safe
from ..ui_kit.chips import Chip
from ..ui_kit.draw import Themed, chevron, focus_ring, smooth, start_align, visual, widget_font
from ..ui_kit.flow import FlowLayout


# ---- plain functions ---------------------------------------------------------------------------------------------
def zoom_to(canvas, lid):
    lyr = safe.layer(lid)
    if lyr is not None and safe.alive(canvas):
        canvas.zoomToSelected(lyr)
    lyr = None


def open_table(iface, lid):
    lyr = safe.layer(lid)
    if lyr is not None:
        iface.showAttributeTable(lyr)
    lyr = None


def save_selected(plugin, lid, name):
    """The selected features of a layer as a new layer: a table of the project's GeoPackage, or, with no project
    folder, the engine's own Save As window. Returns the new layer's name, or "" when the engine's window took over."""
    from .. import project
    from ..project_package import _unique_table

    lyr = safe.layer(lid)
    if lyr is None:
        return ""
    gpkg = project.project_gpkg()
    if not gpkg:
        plugin.iface.setActiveLayer(lyr)
        plugin.iface.actionLayerSaveAs().trigger()
        return ""
    table = _unique_table(gpkg, name)
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = table
    opts.fileEncoding = "UTF-8"
    opts.onlySelectedFeatures = True
    opts.actionOnExistingFile = (QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer if os.path.exists(gpkg)
                                 else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile)
    err, msg, *_ = QgsVectorFileWriter.writeAsVectorFormatV3(lyr, gpkg, QgsProject.instance().transformContext(), opts)
    lyr = None
    if err != QgsVectorFileWriter.WriterError.NoError:
        raise RuntimeError(msg)
    from qgis.core import QgsVectorLayer

    new = QgsVectorLayer(f"{gpkg}|layername={table}", name, "ogr")
    if not new.isValid():
        raise RuntimeError(tr("The new layer could not be opened."))
    QgsProject.instance().addMapLayer(new)
    return name


# ---- widgets -----------------------------------------------------------------------------------------------------
class Disclosure(Themed, QAbstractButton):
    """A quiet heading that opens and closes what is under it: a chevron and a word."""

    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._kbd = False

    def sizeHint(self):
        return QSize(QFontMetrics(widget_font(self, bold=True)).horizontalAdvance(self.text()) + 34, 26)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        c = visual(self, QRect(0, 0, 20, self.height()))
        colour = QColor(t["text_dim"] if not self.underMouse() else t["text"])
        p.save()
        p.translate(c.center().x(), c.center().y())
        if not self.isChecked():
            p.rotate(90 if self.isRightToLeft() else -90)      # the chevron turns to the end of the line
        chevron(p, 0, 0, colour, 4.0, 1.6)
        p.restore()
        f = widget_font(self, bold=True)
        p.setFont(f)
        p.setPen(colour)
        p.setLayoutDirection(self.layoutDirection())
        box = visual(self, QRect(22, 0, self.width() - 22, self.height()))
        p.drawText(box, int(start_align(self) | Qt.AlignmentFlag.AlignVCenter),
                   QFontMetrics(f).elidedText(self.text(), Qt.TextElideMode.ElideRight, box.width()))
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 5)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()


class _Name(QLineEdit):
    escape = pyqtSignal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.escape.emit()
        else:
            super().keyPressEvent(event)


class NameRow(QWidget):
    """A name to type, asked once: the box, Save, and Escape to leave."""

    done = pyqtSignal(str)

    def __init__(self, placeholder, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.edit = _Name()
        self.edit.setPlaceholderText(placeholder)
        self.edit.returnPressed.connect(self._ok)
        self.edit.escape.connect(self.hide)
        row.addWidget(self.edit, 1)
        self.ok = QPushButton(tr("Save"))
        self.ok.setObjectName("Secondary")
        self.ok.clicked.connect(self._ok)
        row.addWidget(self.ok)
        self.hide()

    def ask(self, default=""):
        self.edit.setText(default)
        self.show()
        self.edit.setFocus(Qt.FocusReason.OtherFocusReason)
        self.edit.selectAll()

    def _ok(self, _checked=False):
        name = self.edit.text().strip()
        if name:
            self.hide()
            self.done.emit(name)


class _Code(_Plain):
    """Expression text is code: it always reads left to right."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.setTabChangesFocus(True)
        self.setMinimumHeight(70)
        self.setMaximumHeight(130)


class AfterBar(QWidget):
    """Under both tabs: the three buttons that use the selection, then two folded parts."""

    zoom = pyqtSignal()
    table = pyqtSignal()
    save_layer = pyqtSignal(str)
    save_conditions = pyqtSignal(str)
    load_saved = pyqtSignal(str)
    delete_saved = pyqtSignal(str)
    expression_edited = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._quiet = False
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.buttons = QWidget()
        flow = FlowLayout(self.buttons)
        flow.setContentsMargins(0, 0, 0, 0)
        self.b_save = self._button(tr("Save as a layer"), self._ask_layer_name, flow)
        self.b_table = self._button(tr("Open the table"), self._emit_table, flow)
        self.b_zoom = self._button(tr("Zoom to them"), self._emit_zoom, flow)
        col.addWidget(self.buttons)
        self.layer_name = NameRow(tr("Name of the new layer"))
        self.layer_name.done.connect(self._layer_named)
        col.addWidget(self.layer_name)
        # saved conditions
        self.saved_head = Disclosure(tr("Saved conditions"))
        self.saved_head.toggled.connect(self._toggle_saved)
        col.addWidget(self.saved_head)
        self.saved = QWidget()
        sv = QVBoxLayout(self.saved)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(8)
        self.b_keep = QPushButton(tr("Save these conditions"))
        self.b_keep.setObjectName("Secondary")
        self.b_keep.clicked.connect(self._ask_keep_name)
        row = QHBoxLayout()
        row.addWidget(self.b_keep)
        row.addStretch(1)
        sv.addLayout(row)
        self.keep_name = NameRow(tr("Name of these conditions"))
        self.keep_name.done.connect(self._keep_named)
        sv.addWidget(self.keep_name)
        self.saved_list = QWidget()
        self.saved_flow = FlowLayout(self.saved_list)
        self.saved_flow.setContentsMargins(0, 0, 0, 0)
        sv.addWidget(self.saved_list)
        self.none_saved = QLabel(tr("Nothing is saved for this layer yet."))
        self.none_saved.setObjectName("Hint")
        self.none_saved.setWordWrap(True)
        sv.addWidget(self.none_saved)
        self.saved.hide()
        col.addWidget(self.saved)
        # expression text
        self.adv_head = Disclosure(tr("Advanced: expression text"))
        self.adv_head.toggled.connect(self._toggle_adv)
        col.addWidget(self.adv_head)
        self.adv = QWidget()
        av = QVBoxLayout(self.adv)
        av.setContentsMargins(0, 0, 0, 0)
        av.setSpacing(4)
        self.text = _Code()
        self.text.textChanged.connect(self._typed)
        av.addWidget(self.text)
        self.status = QLabel()
        self.status.setObjectName("Error")
        self.status.setWordWrap(True)
        self.status.hide()
        av.addWidget(self.status)
        self.adv.hide()
        col.addWidget(self.adv)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(450)
        self._timer.timeout.connect(self._emit_expression)
        self.set_selection(0)

    def _button(self, text, slot, flow):
        b = QPushButton(text)
        b.setObjectName("Secondary")
        b.clicked.connect(slot)
        flow.addWidget(b)
        return b

    # -- from the dock ----------------------------------------------------------------------------------------
    def set_selection(self, n):
        """The three buttons work on the selection: they need one."""
        for b, tip in ((self.b_save, tr("Select some features first.")), (self.b_table, tr("Select some features first.")),
                       (self.b_zoom, tr("Select some features first."))):
            b.setEnabled(n > 0)
            b.setToolTip("" if n > 0 else tip)
        self.buttons.setVisible(n > 0)
        if not n:
            self.layer_name.hide()

    def set_saved(self, names):
        for chip in self.saved_list.findChildren(Chip):
            self.saved_flow.removeWidget(chip)
            chip.hide()
            chip.deleteLater()
        for name in names:
            chip = Chip(name, removable=True)
            chip.clicked.connect(self._saved_clicked)
            chip.removed.connect(self._saved_removed)
            self.saved_flow.addWidget(chip)
        self.none_saved.setVisible(not names)

    def set_expression(self, text, error=""):
        """Show the expression of the conditions (not while the user is typing in the box)."""
        if not self.text.hasFocus() and self.text.toPlainText() != text:
            self._quiet = True
            self.text.setPlainText(text)
            self._quiet = False
        self.status.setText(error)
        self.status.setVisible(bool(error))

    def open_advanced(self):
        self.adv_head.setChecked(True)

    def teardown(self):
        self._timer.stop()

    # -- inside -----------------------------------------------------------------------------------------------
    def _toggle_saved(self, on):
        self.saved.setVisible(on)

    def _toggle_adv(self, on):
        self.adv.setVisible(on)

    def _ask_layer_name(self, _checked=False):
        self.layer_name.ask(getattr(self, "layer_default", ""))

    def _ask_keep_name(self, _checked=False):
        self.keep_name.ask("")

    def _layer_named(self, name):
        self.save_layer.emit(name)

    def _keep_named(self, name):
        self.save_conditions.emit(name)

    def _emit_zoom(self, _checked=False):
        self.zoom.emit()

    def _emit_table(self, _checked=False):
        self.table.emit()

    def _saved_clicked(self, _checked=False):
        chip = self.sender()
        if chip is not None:
            self.load_saved.emit(chip.text())

    def _saved_removed(self):
        chip = self.sender()
        if chip is not None:
            self.delete_saved.emit(chip.text())

    def _typed(self):
        if not self._quiet:
            self._timer.start()

    def _emit_expression(self):
        self.expression_edited.emit(self.text.toPlainText())
