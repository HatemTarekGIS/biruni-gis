"""The control of each row kind (lane A).

Every control gives ``show_value(value)``, which fills it with its signals blocked, and emits ``picked(value)`` only for
the user's own action. Nothing here reads or writes a setting. The wheel over a control that was not clicked scrolls the
page instead of changing the value."""
from qgis.core import QgsCoordinateReferenceSystem
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFontDatabase, QIcon, QPainter, QPixmap
from qgis.PyQt.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog,
                                 QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QSizePolicy, QSpinBox, QWidget)

from ..i18n import tr
from ..project_ui.base import KitDialog, button, iso, label
from ..ui_kit import dialogs, safe
from . import model, store

WIDTH = 250                     # the control column
_LRI, _END = "\u2066", "\u2069"
_WIDE = 2_000_000_000


def latin(text):
    """A code or a number, kept left to right inside Arabic text."""
    return _LRI + str(text) + _END


def crs_text(value):
    """"EPSG:22992  name" for a code; other texts (a system without a code) as they are."""
    if not value:
        return tr("(none)")
    crs = QgsCoordinateReferenceSystem(str(value))
    if crs.isValid() and store.CRS_CODE.fullmatch(str(value)):
        return latin(value) + "  " + iso(crs.description())
    return iso(value)


class _Combo(QComboBox):
    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        self.setMaxVisibleItems(14)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class _Spin(QSpinBox):
    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class _Double(QDoubleSpinBox):
    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()

    def textFromValue(self, value):
        text = super().textFromValue(value)
        point = self.locale().decimalPoint()
        return text.rstrip("0").rstrip(point) if point in text else text


class Control(QWidget):
    picked = pyqtSignal(object)

    def __init__(self, row, parent=None):
        super().__init__(parent)
        self.row_data = row
        self.value = None
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(8)

    def show_value(self, value):
        self.value = value

    def commit(self):
        """A value that was typed and not yet confirmed (the window is closing)."""

    def _emit(self, value):
        if self.value is None or not store.same(value, self.value):
            self.picked.emit(value)


class BoolControl(Control):
    def __init__(self, row, parent=None):
        super().__init__(row, parent)
        self.box = QCheckBox()
        self.box.setAccessibleName(row.name)
        self.box.toggled.connect(self._toggled)
        self.lay.addWidget(self.box)
        self.lay.addStretch(1)

    def show_value(self, value):
        super().show_value(value)
        self.box.blockSignals(True)
        self.box.setChecked(bool(value))
        self.box.blockSignals(False)
        self.box.setText(tr("On") if value else tr("Off"))

    def _toggled(self, on):
        self._emit(bool(on))


class ChoiceControl(Control):
    def __init__(self, row, parent=None):
        super().__init__(row, parent)
        self.combo = _Combo()
        self.combo.setAccessibleName(row.name)
        self.combo.activated.connect(self._activated)
        self.lay.addWidget(self.combo, 1)
        self._choices = []

    def show_value(self, value):
        super().show_value(value)
        choices = self.row_data.choice_list()
        combo = self.combo
        combo.blockSignals(True)
        if choices != self._choices:
            self._choices = choices
            combo.clear()
            for _v, shown in choices:
                combo.addItem(shown)
        while combo.count() > len(choices):     # an outside value shown before
            combo.removeItem(combo.count() - 1)
        at = next((i for i, (v, _l) in enumerate(choices) if type(v) is type(value) and v == value), -1)
        if at < 0 and value not in (None, ""):  # a project may hold what the list does not offer
            combo.addItem(latin(value))
            at = combo.count() - 1
        combo.setCurrentIndex(at)
        combo.blockSignals(False)

    def _activated(self, index):
        if 0 <= index < len(self._choices):
            self._emit(self._choices[index][0])


class NumberControl(Control):
    def __init__(self, row, parent=None):
        super().__init__(row, parent)
        whole = row.kind == model.INT
        self.spin = _Spin() if whole else _Double()
        self.spin.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # a framed box loses the style's arrows: a plain number box (the arrow keys still step it)
        self.spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.spin.setKeyboardTracking(False)        # a number is taken when it is complete
        if not whole:
            self.spin.setDecimals(6)
        low = -_WIDE if row.low is None else row.low
        high = _WIDE if row.high is None else row.high
        self.spin.setRange(int(low), int(min(high, _WIDE))) if whole else self.spin.setRange(low, min(high, 1e9))
        self.spin.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.spin.setAccessibleName(row.name)
        self.spin.setFixedWidth(130)
        self.spin.valueChanged.connect(self._changed)
        self.lay.addWidget(self.spin)
        if row.unit:
            self.lay.addWidget(label(row.unit, "Hint", wrap=False))
        self.lay.addStretch(1)
        self._shown = None

    def show_value(self, value):
        super().show_value(value)
        self.spin.blockSignals(True)
        if value is not None:
            self.spin.setValue(int(value) if self.row_data.kind == model.INT else float(value))
        self.spin.blockSignals(False)
        self._shown = self.spin.value()

    def _changed(self, number):
        if number != self._shown:
            self._shown = number
            self.picked.emit(number if self.row_data.kind == model.INT else float(number))

    def commit(self):
        self.spin.interpretText()


class TextControl(Control):
    def __init__(self, row, parent=None):
        super().__init__(row, parent)
        self.edit = QLineEdit()
        self.edit.setMaxLength(store.TEXT_MAX)
        self.edit.setAccessibleName(row.name)
        self.edit.editingFinished.connect(self.commit)
        self.lay.addWidget(self.edit, 1)

    def show_value(self, value):
        super().show_value(value)
        self.edit.blockSignals(True)
        self.edit.setText(str(value or ""))
        self.edit.setCursorPosition(0)
        self.edit.setModified(False)
        self.edit.blockSignals(False)

    def commit(self):
        if self.edit.isModified():
            self.edit.setModified(False)
            self._emit(self.edit.text())


class FontControl(Control):
    def __init__(self, row, parent=None):
        super().__init__(row, parent)
        self.combo = _Combo()
        self.combo.setAccessibleName(row.name)
        self.combo.activated.connect(self._activated)
        self.lay.addWidget(self.combo, 1)

    def show_value(self, value):
        super().show_value(value)
        combo = self.combo
        combo.blockSignals(True)
        if not combo.count():
            combo.addItem(tr("The engine's choice"), "")
            for family in QFontDatabase.families():
                combo.addItem(family, family)
        at = combo.findData(value or "")
        if at < 0:
            combo.addItem(latin(value), value)
            at = combo.count() - 1
        combo.setCurrentIndex(at)
        combo.blockSignals(False)

    def _activated(self, index):
        self._emit(str(self.combo.itemData(index)))


class ColourControl(Control):
    def __init__(self, row, parent=None):
        super().__init__(row, parent)
        self.button = button("", "Secondary", self._pick)
        self.button.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.button.setAccessibleName(row.name)
        self.lay.addWidget(self.button)
        self.lay.addStretch(1)

    def show_value(self, value):
        super().show_value(value)
        swatch = QPixmap(28, 16)
        swatch.fill(QColor(value or "#ffffff"))
        painter = QPainter(swatch)
        painter.setPen(QColor("#7D8790"))
        painter.drawRect(0, 0, 27, 15)
        painter.end()
        self.button.setIcon(QIcon(swatch))
        self.button.setText(str(value or "").upper())

    def ask(self):
        dialog = QColorDialog(QColor(self.value or "#ffffff"), self.window())
        dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        dialog.setOption(QColorDialog.ColorDialogOption.ShowAlphaChannel, True)
        dialog.setWindowTitle(self.row_data.name)
        if not dialogs.run_dialog(dialog):
            return None
        colour = dialog.currentColor()
        return colour.name(QColor.NameFormat.HexArgb if colour.alpha() < 255 else QColor.NameFormat.HexRgb).lower()

    def _pick(self, _checked=False):
        try:
            value = self.ask()
            if value and safe.alive(self):
                self._emit(value)
        except Exception as exc:  # noqa: BLE001 - a slot
            store.log("settings: colour", exc)


class CrsControl(Control):
    """The system in words and a button. A row with its own ``run`` (the project's system) is asked through it."""

    run_asked = pyqtSignal()

    def __init__(self, row, parent=None):
        super().__init__(row, parent)
        self.text = label("", "Value")
        self.text.setMinimumWidth(60)
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.button = button(tr("Choose…"), "Secondary", self._pick)
        self.button.setAccessibleName(tr("Choose…") + " " + row.name)
        self.lay.addWidget(self.text, 1)
        self.lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)

    def show_value(self, value):
        super().show_value(value)
        self.text.setText(crs_text(value))
        self.text.setToolTip(crs_text(value))

    def _pick(self, _checked=False):
        try:
            if self.row_data.run is not None:
                self.run_asked.emit()
                return
            from .. import crs_ui

            current = QgsCoordinateReferenceSystem(str(self.value or ""))
            crs = crs_ui.choose(self.window(), current, "pick")
            if crs is None or not crs.isValid() or not safe.alive(self):
                return
            self._emit(crs.authid() or crs.description())
        except Exception as exc:  # noqa: BLE001 - a slot
            store.log("settings: choose a system", exc)


class FolderControl(Control):
    def __init__(self, row, parent=None):
        super().__init__(row, parent)
        self.text = label("", "Value")
        self.text.setMinimumWidth(60)
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.button = button(tr("Choose…"), "Secondary", self._pick)
        self.button.setAccessibleName(tr("Choose…") + " " + row.name)
        self.lay.addWidget(self.text, 1)
        self.lay.addWidget(self.button)

    def show_value(self, value):
        super().show_value(value)
        from ..project_ui.base import path_text

        self.text.setText(path_text(value) if value else tr("(none)"))
        self.text.setToolTip(str(value or ""))

    def _pick(self, _checked=False):
        try:
            path = QFileDialog.getExistingDirectory(self.window(), self.row_data.name, str(self.value or ""))
            if path and safe.alive(self):
                self._emit(path)
        except Exception as exc:  # noqa: BLE001
            store.log("settings: folder", exc)


class ListDialog(KitDialog):
    """The items of a list row (systems or scales): add and remove, then Save."""

    def __init__(self, plugin, row, items, parent=None):
        super().__init__(plugin, "BiruniSettingsList", row.name, "", row.hint, parent, width=460)
        self.row_data = row
        self.systems = row.kind == model.CRS_LIST
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setMinimumHeight(240)
        self.body.addWidget(self.list, 1)
        for item in items or []:
            self._add_item(item)
        line = QHBoxLayout()
        self.entry = QLineEdit()
        if self.systems:
            self.entry.hide()
            line.addWidget(button(tr("Add a system…"), "Secondary", self._add))
        else:
            self.entry.setPlaceholderText(latin("1:500"))
            self.entry.setMaxLength(12)
            line.addWidget(self.entry, 1)
            line.addWidget(button(tr("Add"), "Secondary", self._add))
        line.addWidget(button(tr("Remove"), "Secondary", self._remove))
        if self.systems:
            line.addStretch(1)
        self.body.addLayout(line)
        self.problem = label("", "Error")
        self.problem.hide()
        self.body.addWidget(self.problem)
        self.save_button = button(tr("Save"), "Primary", self.accept)
        self.foot(end=[button(tr("Cancel"), "Secondary", self.reject), self.save_button])
        self.finish()
        dialogs.only_primary(self, None if not self.systems else self.save_button)

    def _add_item(self, value):
        item = QListWidgetItem(crs_text(value) if self.systems else latin(value))
        item.setData(Qt.ItemDataRole.UserRole, value)
        self.list.addItem(item)

    def items(self):
        return [self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())]

    def add(self, value):
        if value in self.items():
            return
        ok, checked, message = store.validate(self.row_data, self.items() + [value])
        self.problem.setText("" if ok else message)
        self.problem.setVisible(not ok)
        if ok:
            self._add_item(checked[-1])

    def _add(self, _checked=False):
        try:
            if not self.systems:
                text = self.entry.text().strip().replace(" ", "")
                if text:
                    self.add(text if ":" in text else "1:" + text)
                    self.entry.clear()
                return
            from .. import crs_ui

            crs = crs_ui.choose(self, None, "pick")
            if crs is not None and crs.isValid() and safe.alive(self) and crs.authid():
                self.add(crs.authid())
        except Exception as exc:  # noqa: BLE001 - a slot
            store.log("settings: add to a list", exc)

    def _remove(self, _checked=False):
        for item in self.list.selectedItems():
            self.list.takeItem(self.list.row(item))


class ListControl(Control):
    def __init__(self, row, parent=None):
        super().__init__(row, parent)
        self.text = label("", "Value")
        self.text.setMinimumWidth(60)
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        self.button = button(tr("Edit…"), "Secondary", self._pick)
        self.button.setAccessibleName(tr("Edit…") + " " + row.name)
        self.lay.addWidget(self.text, 1)
        self.lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)

    def show_value(self, value):
        super().show_value(list(value or []))
        items = self.value
        shown = ", ".join(items[:4]) + ("…" if len(items) > 4 else "")
        self.text.setText(latin(shown) if items else tr("(none)"))
        self.text.setToolTip("\n".join(latin(v) for v in items[:30]))

    def ask(self):
        plugin = getattr(self.window(), "plugin", None)
        dialog = ListDialog(plugin, self.row_data, self.value, self.window())
        accepted = dialogs.run_dialog(dialog)
        return dialog.items() if accepted else None

    def _pick(self, _checked=False):
        try:
            value = self.ask()
            if value is not None and safe.alive(self):
                self._emit(value)
        except Exception as exc:  # noqa: BLE001
            store.log("settings: list", exc)


class DoorControl(Control):
    run_asked = pyqtSignal()

    def __init__(self, row, parent=None):
        super().__init__(row, parent)
        self.button = button(tr("Open"), "Secondary", self._pressed)
        self.button.setAccessibleName(row.name)
        self.button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.lay.addWidget(self.button)
        self.lay.addStretch(1)

    def _pressed(self, _checked=False):
        self.run_asked.emit()


_KINDS = {model.BOOL: BoolControl, model.CHOICE: ChoiceControl, model.INT: NumberControl, model.FLOAT: NumberControl,
          model.TEXT: TextControl, model.FONT: FontControl, model.COLOUR: ColourControl, model.CRS: CrsControl,
          model.FOLDER: FolderControl, model.CRS_LIST: ListControl, model.SCALES: ListControl,
          model.DOOR: DoorControl}


def make(row, parent=None):
    control = _KINDS[row.kind](row, parent)
    control.setFixedWidth(WIDTH)
    return control
