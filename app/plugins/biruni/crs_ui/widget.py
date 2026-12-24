"""The field a form embeds where it asks for a coordinate system: a list of likely ones and a button for the chooser."""
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsProject
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QWidget

from ..crs import catalog, favourites, names
from ..i18n import tr
from ..ui_kit import safe
from . import facts


def label(crs):
    """"Name · code" for one line."""
    if crs is None or not crs.isValid():
        return tr("No coordinate system")
    entry = catalog.entry_for(crs)
    code = crs.authid()
    return names.display(entry.name, entry.kind) + (f" · {names.isolate(code)}" if code else "")


class CrsField(QWidget):
    """``crs()``, ``setCrs(crs)`` and ``crsChanged(crs)``, as the engine's selection widget has them."""

    crsChanged = pyqtSignal(QgsCoordinateReferenceSystem)

    def __init__(self, parent=None, current=None, purpose="pick", filters=None, **kw):
        super().__init__(parent)
        self.purpose, self.filters, self.kw = purpose, filters, kw
        self._crs = QgsCoordinateReferenceSystem()
        self._items = []
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.combo = QComboBox()
        self.combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.combo.setMinimumContentsLength(18)
        self.combo.activated.connect(self._picked)
        lay.addWidget(self.combo, 1)
        self.button = QPushButton(tr("Choose…"))
        self.button.setAutoDefault(False)
        self.button.setToolTip(tr("Choose a coordinate system"))
        self.button.clicked.connect(self.select)
        lay.addWidget(self.button)
        self.setFocusProxy(self.combo)
        if current is not None and current.isValid():
            self._crs = QgsCoordinateReferenceSystem(current)
        self._fill()

    def crs(self):
        return QgsCoordinateReferenceSystem(self._crs)

    def setCrs(self, crs):
        new = QgsCoordinateReferenceSystem(crs) if crs is not None else QgsCoordinateReferenceSystem()
        changed = new != self._crs
        self._crs = new
        self._fill()
        if changed:
            self.crsChanged.emit(self.crs())

    def _fill(self):
        try:
            items = [self._crs]
            project = QgsProject.instance().crs()
            registry = QgsApplication.coordinateReferenceSystemRegistry()
            for crs in [project] + registry.recentCrs()[:6] + [catalog.crs_of(c) for c in favourites.load()[:12]]:
                if crs.isValid() and all(crs != other for other in items):
                    items.append(crs)
            self._items = items
            self.combo.blockSignals(True)
            self.combo.clear()
            for crs in items:
                self.combo.addItem(label(crs))
            self.combo.setCurrentIndex(0)
            self.combo.blockSignals(False)
            self.combo.setToolTip(label(self._crs))
        except Exception as exc:  # noqa: BLE001 - the field still shows and chooses
            facts.log("coordinate field", exc)

    def showEvent(self, event):
        self._fill()
        super().showEvent(event)

    def _picked(self, index):
        if 0 <= index < len(self._items):
            self.setCrs(self._items[index])

    def select(self, _checked=False):
        from . import choose

        try:
            crs = choose(self.window(), self.crs(), self.purpose, filters=self.filters, **self.kw)
        except Exception as exc:  # noqa: BLE001 - a slot must not raise into Qt
            facts.log("coordinate field", exc)
            return
        if safe.alive(self) and crs is not None and crs.isValid():
            self.setCrs(crs)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.Type.LanguageChange:
            self._fill()
