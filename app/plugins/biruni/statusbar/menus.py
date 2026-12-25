"""Transient controls for the strip. One persistent visibility menu."""
import math

from qgis.core import QgsProject, QgsSettings, QgsSettingsTree
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtWidgets import (QDoubleSpinBox, QHBoxLayout, QLabel, QLineEdit, QMenu,
                                 QWidget, QWidgetAction)

from ..i18n import tr
from ..ui_kit import fmt

HIDDEN = "biruni/statusbar/hidden"
SCALES = (500, 1000, 2000, 5000, 10000, 20000, 25000, 50000, 100000, 500000, 1000000)


def office_scales():
    """The scales the office chose in Settings, else Biruni's list."""
    try:
        entry = QgsSettingsTree.node("map").childSetting("default_scales")
        if entry.exists():
            found = [int(round(float(str(s).split(":")[-1].replace(",", "")))) for s in entry.valueAsVariant()]
            return tuple(s for s in found if s > 0) or SCALES
    except Exception:  # noqa: BLE001 - a list that cannot be read is no list
        pass
    return SCALES


def row(menu, title, field):
    holder = QWidget(menu)
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(12, 4, 12, 4)
    layout.addWidget(QLabel(title))
    layout.addWidget(field, 1)
    action = QWidgetAction(menu)
    action.setDefaultWidget(holder)
    menu.addAction(action)


class Menus:
    def choices(self):
        if self.choice_menu is None:
            self.choice_menu = QMenu(tr("Choose what the bar shows"), self)
            for key, item in self.parts.items():
                if key not in ("more", "copy", "goto"):
                    action = self.choice_menu.addAction(item.title)
                    action.setData(key)
                    action.setCheckable(True)
                    action.setChecked(key not in self.hidden)
            self.choice_menu.triggered.connect(self.choose)
        return self.choice_menu

    def choose(self, action):
        if self.closed:
            return
        if action.isChecked():
            self.hidden.discard(action.data())
        else:
            self.hidden.add(action.data())
        QgsSettings().setValue(HIDDEN, sorted(self.hidden))
        self.fit()

    def contextMenuEvent(self, event):
        if not self.closed:
            self.choices().popup(event.globalPos())

    def popup(self, key):
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.aboutToHide.connect(self.retire)
        if key == "scale":
            settings = QgsProject.instance().viewSettings()
            scales = settings.mapScales() if settings.useProjectScales() else office_scales()
            field = QLineEdit(str(round(self.canvas.scale())))
            field.setMaxLength(24)
            field.returnPressed.connect(self.enter_scale)
            row(menu, tr("Scale"), field)
            lock = menu.addAction(tr("Lock the scale"))
            lock.setCheckable(True)
            lock.setChecked(self.canvas.scaleLocked())
            lock.triggered.connect(self.lock_scale)
            menu.addSeparator()
            for scale in scales:
                action = menu.addAction(fmt.isolate("1:" + fmt.number(scale)))
                action.setData(scale)
                action.triggered.connect(self.zoom)
        else:
            for name in self.overflow:
                item = self.parts[name]
                action = menu.addAction((item.full + " " + item.dim).strip() or item.title)
                action.setData(name)
                action.triggered.connect(self.from_menu)
            if self.overflow:
                menu.addSeparator()
            for name in ("goto", "log"):
                action = menu.addAction(self.parts["goto"].title if name == "goto" else tr("Message log"))
                action.setData(name)
                action.triggered.connect(self.from_menu)
            menu.addSeparator()
            for title, value, low, high, unit, slot in (
                    (tr("Rotation"), self.canvas.rotation(), -360, 360, "°", self.rotate),
                    (tr("Magnifier"), self.canvas.magnificationFactor() * 100, 10, 1000, "%", self.magnify)):
                spin = QDoubleSpinBox()
                spin.setRange(low, high)
                spin.setDecimals(1)
                spin.setSuffix(unit)
                spin.setValue(value)
                spin.setKeyboardTracking(False)
                spin.valueChanged.connect(slot)
                row(menu, title, spin)
            draw = menu.addAction(tr("Draw the map"))
            draw.setCheckable(True)
            draw.setChecked(self.canvas.renderFlag())
            draw.triggered.connect(self.draw_map)
            menu.addMenu(self.choices())
        anchor = self.parts[key]
        if anchor.isHidden():
            anchor = self.parts["more"]
        size = menu.sizeHint()
        x = anchor.width() - size.width() if not self.isRightToLeft() else 0
        menu.popup(anchor.mapToGlobal(QPoint(x, -size.height())))
        return menu

    def retire(self):
        if not self.closed:
            self.sender().deleteLater()

    def from_menu(self):
        if not self.closed:
            self.activate(self.sender().data())

    def rotate(self, value):
        if not self.closed:
            self.canvas.setRotation(value)
            self.canvas.refresh()

    def magnify(self, value):
        if not self.closed:
            self.canvas.setMagnificationFactor(value / 100)

    def draw_map(self, enabled):
        if not self.closed:
            self.canvas.setRenderFlag(enabled)

    def lock_scale(self, enabled):
        if not self.closed:
            self.canvas.setScaleLocked(enabled)

    def zoom(self):
        if not self.closed:
            self.canvas.zoomScale(self.sender().data())

    def enter_scale(self):
        if self.closed:
            return
        field = self.sender()
        try:
            value = float(field.text().split(":")[-1].replace(",", ""))
            if math.isfinite(value) and 0 < value <= 1e12:
                field.window().hide()
                self.canvas.zoomScale(value)
                return
        except ValueError:
            pass
        field.selectAll()
