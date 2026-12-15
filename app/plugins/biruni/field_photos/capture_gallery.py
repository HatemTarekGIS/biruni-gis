"""The template gallery: cards for the built-in and office templates.

Frozen API (other screens build on it): `TemplateGallery(mode="manage"|"pick")`, signals `picked(id)`,
`useRequested(id)`, `editRequested(id)`, and `current()`, `reload()`, `select(id)`.
This is the skeleton: cards, search and selection. Category chips, the preview pane and the menu actions
(export, history, delete) arrive with the template editor."""
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from ..i18n import tr
from . import capture_library
from .capture_ui import CardFrame, Chip, EmptyState, FlowGrid, IconBadge, MoreButton, SearchBox, lri, qss, tokens

CARD_SIZE = (260, 168)


def _source_chip(entry):
    src = entry["source"]
    if src == "builtin":
        return tr("Built-in"), "neutral"
    if src == "modified":
        return tr("Office version"), "accent"
    return tr("Custom v{n}").format(n=entry["rev"]), "accent"


def _summary_line(entry):
    s = entry["summary"]
    return tr("{items} items  ·  {questions} questions  ·  {photos} photos").format(
        items=s["nodes"], questions=s["questions"] + s["job_questions"], photos=s["photos_min"])


class TemplateCard(CardFrame):
    """One template: icon, title, description, origin chip and a size line."""

    def __init__(self, entry, with_menu=False, parent=None):
        super().__init__(parent)
        self.entry = entry
        self.setFixedSize(*CARD_SIZE)
        self.setToolTip(entry["title"])
        top = QHBoxLayout()
        self.badge = IconBadge(entry["meta"].get("icon") or "template", 36)
        top.addWidget(self.badge)
        top.addStretch(1)
        text, kind = _source_chip(entry)
        self.chip = Chip(text, kind)
        top.addWidget(self.chip)
        self.more = None
        if with_menu:
            self.more = MoreButton()
            top.addWidget(self.more)
        self.body.addLayout(top)
        self.title = QLabel(entry["title"])
        self.title.setObjectName("Title")
        self.title.setWordWrap(True)
        self.body.addWidget(self.title)
        self.desc = QLabel(entry["meta"].get("desc", ""))
        self.desc.setObjectName("Hint")
        self.desc.setWordWrap(True)
        self.desc.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeading)
        self.body.addWidget(self.desc, 1)
        self.summary = QLabel(_summary_line(entry))
        self.summary.setObjectName("Hint")
        self.body.addWidget(self.summary)
        base = entry["meta"].get("base")
        if base:
            self.summary.setToolTip(tr("Based on {base}").format(base=lri(base)))


class TemplateGallery(QWidget):
    """Template cards with a search box. `mode="pick"` selects a template for a new job; `"manage"` is the
    Templates tab (the selected card also offers the menu)."""

    picked = pyqtSignal(str)
    useRequested = pyqtSignal(str)
    editRequested = pyqtSignal(str)

    def __init__(self, mode="manage", settings_dir=None, entries_fn=None, parent=None):
        super().__init__(parent)
        if mode not in ("manage", "pick"):
            raise ValueError(f"bad gallery mode: {mode!r}")
        self.mode = mode
        self._settings_dir = settings_dir
        self._entries_fn = entries_fn
        self._entries = []
        self._cards = {}
        self._selected = None
        self._filter = ""
        self.setObjectName("CapGallery")

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        self.search = SearchBox(tr("Search templates"))
        self.search.changed.connect(self.setFilter)
        v.addWidget(self.search)
        self.grid = FlowGrid(cell=CARD_SIZE, spacing=12)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setWidget(self.grid)
        v.addWidget(self.scroll, 1)
        self.empty = EmptyState("search", tr("No templates match"), tr("Try another word."))
        self.empty.setVisible(False)
        v.addWidget(self.empty, 1)
        self.setStyleSheet(qss(tokens(self), "CapGallery"))
        self.reload()

    # -- data ----------------------------------------------------------------------------------------------------------
    def _load(self):
        if self._entries_fn is not None:
            return list(self._entries_fn())
        return capture_library.entries(self._settings_dir)

    def reload(self):
        """Rebuild the cards from the library; keeps the selection when that template still exists."""
        keep = self._selected
        self._entries = self._load()
        self._rebuild()
        self.select(keep if keep in self._cards else None)

    def setFilter(self, text):  # noqa: N802
        self._filter = (text or "").strip().casefold()
        self._rebuild()
        if self._selected not in self._cards:
            self._selected = None

    def _matches(self, e):
        if not self._filter:
            return True
        hay = " ".join([e["title"], e["id"], e["meta"].get("desc", ""), " ".join(e["meta"].get("tags", ()))]).casefold()
        return all(w in hay for w in self._filter.split())

    def _rebuild(self):
        self.grid.clear()
        self._cards = {}
        for e in self._entries:
            if not self._matches(e):
                continue
            card = TemplateCard(e, with_menu=self.mode == "manage")
            card.clicked.connect(lambda sid=e["id"]: self.select(sid))
            card.activated.connect(lambda sid=e["id"]: self._activate(sid))
            if card.more is not None:
                card.more.add(tr("Use in a new job"), lambda sid=e["id"]: self.useRequested.emit(sid), "plus")
                card.more.add(tr("Edit") if e["source"] != "builtin" else tr("Customise a copy"),
                              lambda sid=e["id"]: self.editRequested.emit(sid), "template")
            self._cards[e["id"]] = card
            self.grid.addCard(card)
        has = bool(self._cards)
        self.scroll.setVisible(has)
        self.empty.setVisible(not has)
        if self._selected in self._cards:
            self._cards[self._selected].setSelected(True)

    # -- selection ----------------------------------------------------------------------------------------------------
    def current(self):
        """The id of the selected template, or None."""
        return self._selected if self._selected in self._cards else None

    def select(self, sid):
        """Select a template card by id (None clears the selection)."""
        for k, c in self._cards.items():
            c.setSelected(k == sid)
        self._selected = sid if sid in self._cards else None
        if self._selected is not None:
            self.scroll.ensureWidgetVisible(self._cards[self._selected])

    def entry(self, sid=None):
        sid = sid or self.current()
        return next((e for e in self._entries if e["id"] == sid), None)

    def _activate(self, sid):
        self.select(sid)
        (self.picked if self.mode == "pick" else self.useRequested).emit(sid)

    def card_ids(self):
        """Ids of the cards shown now, in order."""
        return list(self._cards)
