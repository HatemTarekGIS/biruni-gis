"""The Location tab: three numbered steps (the layer, the relation, the reference), then one sentence that reads the
whole request back. The step to do next is the active one; the sentence says what is missing until nothing is."""
from qgis.PyQt.QtCore import QRegularExpression, pyqtSignal
from qgis.PyQt.QtGui import QRegularExpressionValidator
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import tr
from ..ui_kit import fmt
from ..ui_kit.banner import Banner
from .relation_grid import RelationGrid
from .rows import clean_number, short
from .steps import CheckOption, LayerField, StepBlock
from .values import ListChooser

PICTURES = {"intersect": "rel_intersect", "inside": "rel_inside", "contain": "rel_contain", "touch": "rel_touch",
            "near": "rel_near", "apart": "rel_apart"}
FSI, PDI = "\u2068", "\u2069"      # first-strong isolate: a layer's name keeps its own direction inside the sentence


def relation_cards():
    """(key, picture, one word, one line) of the six relations."""
    return [("intersect", PICTURES["intersect"], tr("Intersect"), tr("Share at least one point")),
            ("inside", PICTURES["inside"], tr("Inside"), tr("Fall inside the reference")),
            ("contain", PICTURES["contain"], tr("Contain"), tr("Contain the reference")),
            ("touch", PICTURES["touch"], tr("Touch"), tr("Meet only at the border")),
            ("near", PICTURES["near"], tr("Near"), tr("Within a distance of the reference")),
            ("apart", PICTURES["apart"], tr("Apart"), tr("Do not intersect it"))]


def request_sentence(key, target, reference, metres):
    """The whole request as one plain sentence; the template is translated whole so each language orders it as it must."""
    template = {"intersect": tr("The features of «{target}» that intersect «{reference}» will be selected"),
                "inside": tr("The features of «{target}» that are inside «{reference}» will be selected"),
                "contain": tr("The features of «{target}» that contain «{reference}» will be selected"),
                "touch": tr("The features of «{target}» that touch the border of «{reference}» will be selected"),
                "near": tr("The features of «{target}» that are within {n} m of «{reference}» will be selected"),
                "apart": tr("The features of «{target}» that do not intersect «{reference}» will be selected")}[key]
    return template.format(target=FSI + target + PDI, reference=FSI + reference + PDI, n=fmt.number(metres))


def next_step_text(has_target, has_relation):
    """What to do next, for a request that is not complete."""
    if not has_target:
        return tr("Next step: choose the layer to select from")
    if not has_relation:
        return tr("Next step: choose how the features relate to the reference layer")
    return tr("Next step: choose the reference layer")


class LocationTab(QWidget):
    target_chosen = pyqtSignal(str)
    reference_chosen = pyqtSignal(str)
    relation_chosen = pyqtSignal(str)
    distance_changed = pyqtSignal(float)
    only_selected_toggled = pyqtSignal(bool)
    in_view_toggled = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._relation = ""
        self._metres = 50.0
        self._names = ("", "")           # the names of the target and the reference, for the sentence
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)

        self.notice = Banner("info", "")          # a table without shapes: it can only be selected by data
        self.notice.hide()
        col.addWidget(self.notice)

        # ---- 1. the layer -------------------------------------------------------------------------------------
        self.step1 = StepBlock(1, tr("Layer to select from"))
        self.step1.body.addWidget(self._caption(tr("Layer")))
        self.target = LayerField("")
        self.step1.body.addWidget(self.target)
        self.target_count = QLabel("")
        self.target_count.setObjectName("Hint")
        self.step1.body.addWidget(self.target_count)
        col.addWidget(self.step1)

        # ---- 2. the relation ----------------------------------------------------------------------------------
        self.step2 = StepBlock(2, tr("Spatial relation"))
        self.cards = RelationGrid()
        self.cards.set_cards(relation_cards())
        self.cards.chosen.connect(self._card_chosen)
        self.step2.body.addWidget(self.cards)
        self.distance_row = QWidget()               # only with "near"
        row = QHBoxLayout(self.distance_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self._caption(tr("Distance")))
        self.edit = QLineEdit(fmt.number(self._metres))
        self.edit.setMinimumWidth(110)
        self.edit.setValidator(QRegularExpressionValidator(QRegularExpression(r"^[\d٠-٩۰-۹]*[.٫]?[\d٠-٩۰-۹]*$"), self.edit))
        self.edit.textEdited.connect(self._distance_edited)
        row.addWidget(self.edit)
        row.addWidget(self._caption(tr("m")))
        row.addStretch(1)
        self.distance_row.hide()
        self.step2.body.addWidget(self.distance_row)
        col.addWidget(self.step2)

        # ---- 3. the reference ---------------------------------------------------------------------------------
        self.step3 = StepBlock(3, tr("Reference layer"))
        self.step3.body.addWidget(self._caption(tr("Layer")))
        self.reference = LayerField("")
        self.step3.body.addWidget(self.reference)
        self.options = QWidget()
        ov = QVBoxLayout(self.options)
        ov.setContentsMargins(0, 4, 0, 0)
        ov.setSpacing(6)
        self.only_selected = CheckOption("")
        self.only_selected.toggled.connect(self._selected_toggled)
        self.in_view = CheckOption(tr("Only reference features in view"))
        self.in_view.toggled.connect(self._view_toggled)
        ov.addWidget(self.in_view)
        ov.addWidget(self.only_selected)
        self.only_selected.hide()
        self.step3.body.addWidget(self.options)
        col.addWidget(self.step3)

        # ---- the whole request, read back -----------------------------------------------------------------------
        self.readback = Banner("info", "")
        self.readback.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        col.addWidget(self.readback)
        col.addStretch(1)
        self._show_readback(False)

    @staticmethod
    def _caption(text):
        lab = QLabel(text)
        lab.setObjectName("Hint")
        return lab

    # -- from the dock ----------------------------------------------------------------------------------------
    def apply(self, st):
        """st: targets, refs ([(lid, name)]), target, reference, relation ("" when the part is off), distance,
        only_selected, ref_selected (a count), ref_name, in_view, no_geometry (a reason text or ""),
        target_count (the layer's feature count, optional)."""
        self._busy = True
        try:
            self._relation, self._metres = st["relation"], st["distance"]
            self.target.set_chooser(self._chooser(st["targets"], st["target"], self._emit_target))
            target_name = next((n for k, n in st["targets"] if k == st["target"]), "")
            self.target.set_value(target_name, st["target"])
            self.reference.set_chooser(self._chooser(st["refs"], st["reference"], self._emit_reference))
            ref_name = next((n for k, n in st["refs"] if k == st["reference"]), "")
            self.reference.set_value(ref_name, st["reference"])
            self._names = (target_name, ref_name)
            count = st.get("target_count")
            self.target_count.setText(tr("{n} features").format(n=fmt.count(count)) if count is not None and target_name else "")
            self.target_count.setVisible(bool(self.target_count.text()))
            self.cards.set_current(st["relation"])
            reason = st.get("no_geometry") or ""
            for key, *_ in relation_cards():
                self.cards.set_reason(key, reason)
            self.notice.set_text(reason)
            self.notice.setVisible(bool(reason))
            for step in (self.step2, self.step3):
                step.setEnabled(not reason)
                step.setVisible(not reason)
            self.distance_row.setVisible(st["relation"] == "near" and not reason)
            if not self.edit.hasFocus():
                self.edit.setText(fmt.number(self._metres))
            n = st.get("ref_selected", 0)
            self.only_selected.setVisible(n > 0 and not reason)
            if n > 0:
                self.only_selected.setText(tr("Only the {n} selected features of {layer}").format(
                    n=fmt.count(n), layer=short(st.get("ref_name", ""), 40)))
                self.only_selected.setToolTip(tr("Only the {n} selected features of {layer}").format(
                    n=fmt.count(n), layer=st.get("ref_name", "")))
            self.only_selected.setChecked(bool(st.get("only_selected")) and n > 0)
            self.in_view.setChecked(bool(st.get("in_view")))
            self._steps(bool(st["target"]), bool(st["relation"]), bool(st["reference"]), bool(reason))
        finally:
            self._busy = False

    def _steps(self, has_target, has_relation, has_reference, off):
        """The first step that is not done is the active one; the others are calm."""
        done = (has_target, has_relation, has_reference)
        nxt = next((i for i, ok in enumerate(done) if not ok), -1)
        for i, step in enumerate((self.step1, self.step2, self.step3)):
            step.set_state("active" if i == nxt and not (off and i > 0) else "done" if done[i] else "todo")
        self._show_readback(not off)
        if off:
            return
        if all(done):
            self.readback.set_kind("success")
            self.readback.set_text(request_sentence(self._relation, self._names[0], self._names[1], self._metres))
        else:
            self.readback.set_kind("info")
            self.readback.set_text(next_step_text(has_target, has_relation))

    def _show_readback(self, on):
        self.readback.setVisible(on)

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
            self._metres = max(0.0, float(value))
            if self._relation and self.readback.kind == "success":
                self.readback.set_text(request_sentence(self._relation, self._names[0], self._names[1], self._metres))
            self.distance_changed.emit(self._metres)

    def _selected_toggled(self, on):
        if not self._busy:
            self.only_selected_toggled.emit(on)

    def _view_toggled(self, on):
        if not self._busy:
            self.in_view_toggled.emit(on)
