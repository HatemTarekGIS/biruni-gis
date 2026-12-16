"""The Data tab: one sentence ("Select from [Parcels] those that meet [all conditions]") and the cards under it."""
from qgis.PyQt.QtCore import pyqtSignal
from qgis.PyQt.QtWidgets import QCalendarWidget, QVBoxLayout, QWidget

from ..i18n import tr
from ..ui_kit import tokens as tk
from ..ui_kit.banner import Banner
from ..ui_kit.sentence import Sentence, Slot
from .rows import GroupView, pill
from .values import ListChooser, style_calendar


class DataTab(QWidget):
    changed = pyqtSignal()
    target_chosen = pyqtSignal(str)
    released = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lid = ""
        self._fields = []
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.target = pill(Slot(""))
        self.mode = pill(Slot(""))
        self.mode.set_items([("all", tr("all conditions")), ("any", tr("any condition"))], "all")
        self.mode.chosen.connect(self._mode_chosen)
        self.sentence = Sentence(tr("Select from {target} those that meet {mode}"), {"target": self.target, "mode": self.mode})
        col.addWidget(self.sentence)
        self.custom = Banner("info", tr("The conditions are taken from the expression text below."), tr("Back to the conditions"))
        self.custom.action.connect(self._released)
        self.custom.hide()
        col.addWidget(self.custom)
        self.root = GroupView([], "", 0)
        self.root.changed.connect(self._changed)
        col.addWidget(self.root)
        col.addStretch(1)

    # -- the layer --------------------------------------------------------------------------------------------
    def set_layers(self, items, current):
        """items [(lid, name)]; the sentence shows ``current``."""
        chooser = ListChooser(current=current)
        chooser.set_items([(k, n) for k, n in items], searchable=len(items) > 8)
        chooser.picked.connect(self._target_picked)
        self.target.set_chooser(chooser)
        self._chooser = chooser
        name = next((n for k, n in items if k == current), "")
        self.target.set_value(name, current)

    def set_target(self, lid, name, fields):
        """The layer (id, name, [(field, kind, alias)]) the conditions are about. A new layer clears the rows."""
        changed = lid != self._lid
        self._lid = lid
        self._fields = list(fields)
        self.target.set_value(name, lid)
        if changed:
            self.root.set_fields(self._fields, lid)
            self.root.clear()
        else:
            self.root.set_fields(self._fields, lid)

    def _target_picked(self, lid):
        self.target.close_popup()
        if lid != self._lid:
            self.target_chosen.emit(lid)

    # -- the conditions ---------------------------------------------------------------------------------------
    def group(self):
        g = self.root.to_group()
        return g

    def set_group(self, group):
        self.mode.set_current(group.mode)
        self.root.set_group(group)

    def set_mode(self, mode):
        self.mode.set_current(mode)
        self.root.set_mode(mode)

    def ensure_one(self):
        """A first, empty condition so a new user sees what a condition looks like."""
        if self.root.count_items() == 0 and self._fields and not self.custom.isVisible():
            self.root.add_condition(None, notify=False)

    def clear(self):
        self.root.clear()
        self.changed.emit()

    def set_locked(self, on):
        """While a custom expression stands in for the conditions the cards are shown but cannot be edited."""
        self.custom.setVisible(on)
        self.root.setEnabled(not on)
        self.mode.setEnabled(not on)

    def locked(self):
        return self.custom.isVisible()

    def _mode_chosen(self, key):
        self.root.mode = key
        self.changed.emit()

    def _changed(self):
        self.changed.emit()

    def _released(self):
        self.released.emit()

    def recolor(self):
        t = tk.ambient(self)
        self.root.recolor(t)
        for g in self.root.findChildren(GroupView):
            g.recolor(t)
        for cal in self.findChildren(QCalendarWidget):
            style_calendar(cal, t)

    def teardown(self):
        self.root.teardown()
