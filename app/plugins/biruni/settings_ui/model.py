"""The data the Settings window is made of: pages of rows. No window and no settings here.

Texts. A page module writes ``name=tr("...")``, ``hint=tr("...")``, ``words=tr("...")``, so a row holds the text of the
running language (fixed when the module is imported). ``texts(row.name)`` gives that text back together with its
English source and its Arabic, for the search.

Choices: a tuple of ``(value, label)`` pairs, or a callable that returns one. Values are our own neutral words (or
numbers, or truth values), never an engine's text: they travel in the office file. ``store.mapping`` turns them into
the engine's text.

``run``: a door's or a note's action is called as ``run(plugin, parent)``; ``parent`` is the settings window (or None).
``available``: a callable without arguments; False hides or locks the row. A row whose setting is missing in this
engine is unavailable too: ask ``row.is_available()``.
"""
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .. import i18n

PC, PROJECT = "pc", "project"
SCOPES = (PC, PROJECT)

BOOL, INT, FLOAT, CHOICE, TEXT = "bool", "int", "float", "choice", "text"
CRS, CRS_LIST, COLOUR, SCALES, FONT, FOLDER, DOOR = "crs", "crs_list", "colour", "scales", "font", "folder", "door"
KINDS = (BOOL, INT, FLOAT, CHOICE, TEXT, CRS, CRS_LIST, COLOUR, SCALES, FONT, FOLDER, DOOR)

NOW, NEXT_USE, NEXT_LAYER, NEXT_PROJECT, RESTART = "now", "next_use", "next_layer", "next_project", "restart"
EFFECTS = (NOW, NEXT_USE, NEXT_LAYER, NEXT_PROJECT, RESTART)

OPTIONS_WINDOW, PROJECT_WINDOW = "options", "project"


@dataclass(eq=False)
class Row:
    id: str
    page: str
    group: str                      # the heading, translated; rows of one group follow each other
    scope: str                      # PC or PROJECT
    kind: str
    name: str
    hint: str
    words: str = ""                 # synonyms for the search: "unit; metre; feet"
    choices: Any = None
    low: Optional[float] = None     # INT and FLOAT: the limits, both included
    high: Optional[float] = None
    unit: str = ""                  # shown beside the control
    store: Any = None               # one of store.tree / plain / own / project; None for a DOOR
    effect: str = NOW
    portable: bool = False          # travels in the office file
    twin: str = ""                  # a project row: the id of the program row new projects take their value from
    available: Optional[Callable] = None
    run: Optional[Callable] = None  # DOOR: run(plugin, parent)

    def __post_init__(self):
        bind = getattr(self.store, "bind", None)
        if bind is not None:
            bind(self)              # the store validates what it reads and writes by this row

    def choice_list(self):
        """[(value, label)], whether ``choices`` is a list or a callable."""
        choices = self.choices() if callable(self.choices) else self.choices
        return list(choices or ())

    def is_available(self):
        """False: the setting is missing in this engine, or ``available()`` says no. Never raises."""
        try:
            if self.store is not None and not self.store.available():
                return False
            return self.available is None or bool(self.available())
        except Exception:  # noqa: BLE001 - an unreadable row is left out
            return False


@dataclass(eq=False)
class Page:
    id: str
    title: str
    icon: str
    rows: tuple = ()
    notes: Optional[Callable] = None     # notes(project) -> [Note]
    engine: tuple = field(default=())    # [(label, "options" | "project", engine page object name)]


@dataclass
class Note:
    level: str                      # "info" or "warning"
    text: str
    label: str = ""                 # the button's text; empty: no button
    run: Optional[Callable] = None  # run(plugin, parent)


_cache = {}


def texts(shown):
    """[the text as shown, its English source, its Arabic], without repeats. For the search."""
    english = shown
    if i18n.lang() != "en":
        english = next((k for k, v in i18n._strings.items() if v == shown), shown)
    if "ar" not in _cache:
        try:
            _cache["ar"] = i18n.load_strings("ar")
        except (OSError, ValueError):
            _cache["ar"] = {}
    return list(dict.fromkeys(t for t in (shown, english, _cache["ar"].get(english, "")) if t))
