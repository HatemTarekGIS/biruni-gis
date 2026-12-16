"""The Location tab: a sentence, six cards that draw each relation, a distance when it is needed."""
from qgis.PyQt.QtCore import QRegularExpression, pyqtSignal
from qgis.PyQt.QtGui import QRegularExpressionValidator
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QVBoxLayout, QWidget

from ..i18n import tr
from ..ui_kit import fmt
from ..ui_kit.cards import CardGrid
from ..ui_kit.chips import Chip
from ..ui_kit.flow import FlowLayout
from ..ui_kit.sentence import Sentence, Slot
from .rows import clean_number, fit_chip, pill, short
from .values import ListChooser

PICTURES = {"intersect": "rel_intersect", "inside": "rel_inside", "contain": "rel_contain", "touch": "rel_touch",
            "near": "rel_near", "apart": "rel_apart"}


def relation_cards():
    """(key, picture, one word, one line) of the six relations."""
    return [("intersect", PICTURES["intersect"], tr("Intersect"), tr("Share at least one point")),
            ("inside", PICTURES["inside"], tr("Inside"), tr("Fall inside the reference")),
            ("contain", PICTURES["contain"], tr("Contain"), tr("Contain the reference")),
            ("touch", PICTURES["touch"], tr("Touch"), tr("Meet only at the border")),
            ("near", PICTURES["near"], tr("Near"), tr("Within a distance of the reference")),
            ("apart", PICTURES["apart"], tr("Apart"), tr("Do not intersect it"))]


def relation_words(key, metres):
    """The words that go in the sentence for a relation."""
    return {"intersect": tr("intersect"), "inside": tr("are inside"), "contain": tr("contain"),
            "touch": tr("touch the border of"), "near": tr("are within {n} m of").format(n=fmt.number(metres)),
            "apart": tr("do not intersect")}[key]


class LocationTab(QWidget):
    target_chosen = pyqtSignal(str)
    reference_chosen = pyqtSignal(str)
    relation_chosen = pyqtSignal(str)
    distance_changed = pyqtSignal(float)
    only_selected_toggled = pyqtSignal(bool)
    in_view_toggled = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._relation = ""
        self._metres = 50.0
        self._busy = False
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.target = pill(Slot(""))
        self.relation = pill(Slot(""))
        self.reference = pill(Slot(""))
        self.sentence = Sentence(tr("Select from {target} those that {relation} {reference}"),
                                 {"target": self.target, "relation": self.relation, "reference": self.reference})
        col.addWidget(self.sentence)
        self.cards = CardGrid()
        self.cards.set_cards(relation_cards())
        self.cards.chosen.connect(self._card_chosen)
        col.addWidget(self.cards)
        self.relation.set_items([(k, relation_words(k, self._metres)) for k, *_ in relation_cards()])
        self.relation.chosen.connect(self._card_chosen)
        # the distance, only with "near"
        self.distance_row = QWidget()
        row = QHBoxLayout(self.distance_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        lab = QLabel(tr("Distance"))
        lab.setObjectName("Hint")
        row.addWidget(lab)
        self.edit = QLineEdit(fmt.number(self._metres))
        self.edit.setFixedWidth(96)
        self.edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"^[\d٠-٩۰-۹]*[.٫]?[\d٠-٩۰-۹]*$"), self.edit))
        self.edit.textEdited.connect(self._distance_edited)
        row.addWidget(self.edit)
        unit = QLabel(tr("m"))
        unit.setObjectName("Hint")
        row.addWidget(unit)
        row.addStretch(1)
        self.distance_row.hide()
        col.addWidget(self.distance_row)
        # what counts as the reference
        self.options = QWidget()
        flow = FlowLayout(self.options)
        flow.setContentsMargins(0, 0, 0, 0)
        self.only_selected = Chip("", checkable=True)
        self.only_selected.toggled.connect(self._selected_toggled)
        self.in_view = fit_chip(Chip(tr("Only reference features in view"), checkable=True))
        self.in_view.toggled.connect(self._view_toggled)
        flow.addWidget(self.only_selected)
        flow.addWidget(self.in_view)
        self.only_selected.hide()
        col.addWidget(self.options)
        col.addStretch(1)

    # -- from the dock ----------------------------------------------------------------------------------------
    def apply(self, st):
        """st: targets, refs ([(lid, name)]), target, reference, relation ("" when the part is off), distance,
        only_selected, ref_selected (a count), ref_name, in_view, no_geometry (a reason text or "")."""
        self._busy = True
        try:
            self._relation, self._metres = st["relation"], st["distance"]
            self.target.set_chooser(self._chooser(st["targets"], st["target"], self._emit_target))
            self.target.set_value(next((n for k, n in st["targets"] if k == st["target"]), ""), st["target"])
            self.reference.set_chooser(self._chooser(st["refs"], st["reference"], self._emit_reference))
            self.reference.set_value(next((n for k, n in st["refs"] if k == st["reference"]), ""), st["reference"])
            self.relation.set_items([(k, relation_words(k, self._metres)) for k, *_ in relation_cards()])
            if st["relation"]:
                self.relation.set_current(st["relation"])
            else:
                self.relation.set_value("…", "")
            self.cards.set_current(st["relation"])
            reason = st.get("no_geometry") or ""
            for key, *_ in relation_cards():
                self.cards.set_reason(key, reason)
            self.relation.setEnabled(not reason)
            self.reference.setEnabled(not reason)
            self.distance_row.setVisible(st["relation"] == "near" and not reason)
            if not self.edit.hasFocus():
                self.edit.setText(fmt.number(self._metres))
            n = st.get("ref_selected", 0)
            self.only_selected.setVisible(n > 0 and not reason)
            if n > 0:
                self.only_selected.setText(tr("Only the {n} selected features of {layer}").format(
                    n=fmt.count(n), layer=short(st.get("ref_name", ""), 22)))
                fit_chip(self.only_selected)
                self.only_selected.setToolTip(tr("Only the {n} selected features of {layer}").format(
                    n=fmt.count(n), layer=st.get("ref_name", "")))
            self.only_selected.setChecked(bool(st.get("only_selected")) and n > 0)
            self.in_view.setChecked(bool(st.get("in_view")))
            self.options.setVisible(not reason)
        finally:
            self._busy = False

    def _chooser(self, items, current, picked):
        chooser = ListChooser(current=current)
        chooser.set_items(list(items), searchable=len(items) > 8)
        chooser.picked.connect(picked)
        return chooser

    # -- to the dock ------------------------------------------------------------------------------------------
    def _emit_target(self, lid):
        self.target.close_popup()
        self.target_chosen.emit(lid)

    def _emit_reference(self, lid):
        self.reference.close_popup()
        self.reference_chosen.emit(lid)

    def _card_chosen(self, key):
        if not self._busy:
            self.relation_chosen.emit(key)

    def _distance_edited(self, text):
        value = clean_number(text)
        if value and not self._busy:
            self.distance_changed.emit(max(0.0, float(value)))

    def _selected_toggled(self, on):
        if not self._busy:
            self.only_selected_toggled.emit(on)

    def _view_toggled(self, on):
        if not self._busy:
            self.in_view_toggled.emit(on)
