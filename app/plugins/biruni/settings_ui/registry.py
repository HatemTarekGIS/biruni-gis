"""Collects the pages of the window from the ``pages_*`` modules, and checks them.

A module that fails to load is left out and logged; the others are shown. The order of ``MODULES`` is the order of the
pages in the window («هذا المشروع» is the window's own list of the rows of scope PROJECT).
"""
import importlib
import re
import sys

from . import model, store

MODULES = ("pages_office", "pages_coords", "pages_editing", "pages_look", "pages_files", "pages_tools", "pages_net",
           "pages_speed", "pages_advanced")
# a row of the office file may not have a settings key with one of these words ...
DENIED_KEY = re.compile(r"key|token|secret|password|authcfg|identity|seed|credential|proxy|trust|allowed|dir|folder|"
                        r"path|recent|last", re.IGNORECASE)
# ... except these two, which hold a truth value and only happen to contain "path" and "last"
SAFE_KEYS = ("core/default-project-paths-relative", "digitizing/reuse-last-values")
ROW_ID = re.compile(r"[a-z][a-z0-9_]*(\.[a-z0-9_]+)*")

_state = {"pages": None, "failed": []}


def _load():
    pages, failed = [], []
    for name in MODULES:
        try:
            module = importlib.import_module(f".{name}", __package__)
            found = list(module.PAGES)
            if not all(isinstance(p, model.Page) and all(isinstance(r, model.Row) for r in p.rows) for p in found):
                raise TypeError("PAGES holds something that is not a page of rows")
            pages.extend(found)
        except Exception as exc:  # noqa: BLE001 - one page less, never no window
            store.log(f"settings: page module {name} left out", exc)
            failed.append(name)
    _state["pages"], _state["failed"] = pages, failed


def reload():
    """Forget the collected pages and the page modules (a test; the next call imports them again)."""
    for name in MODULES:
        sys.modules.pop(f"{__package__}.{name}", None)
    _state["pages"], _state["failed"] = None, []


def pages():
    if _state["pages"] is None:
        _load()
    return list(_state["pages"])


def rows():
    return [r for p in pages() for r in p.rows]


def row(row_id):
    """The row with this id, or None."""
    return next((r for r in rows() if r.id == row_id), None)


def check():
    """[problem] - empty when every page and row is consistent. Reads, never writes."""
    problems = [f"page module {name} failed to load" for name in _state["failed"]] if pages() is not None else []
    seen_pages, seen_rows, seen_keys = set(), {}, {}
    for page in pages():
        if page.id in seen_pages:
            problems.append(f"page {page.id}: the id is used twice")
        seen_pages.add(page.id)
        if not page.title:
            problems.append(f"page {page.id}: no title")
        for entry in page.engine:
            if len(entry) != 3 or entry[1] not in (model.OPTIONS_WINDOW, model.PROJECT_WINDOW) or not all(entry):
                problems.append(f"page {page.id}: bad engine door {entry!r}")
        for r in page.rows:
            if r.id in seen_rows:
                problems.append(f"{r.id}: the id is used twice")
            seen_rows.setdefault(r.id, r)
    for page in pages():
        for r in page.rows:
            try:
                problems.extend(f"{r.id}: {text}" for text in _check_row(page, r, seen_rows, seen_keys))
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{r.id}: check failed: {type(exc).__name__}: {exc}")
    return problems


def _check_row(page, r, by_id, seen_keys):
    out = []
    if not ROW_ID.fullmatch(r.id):
        out.append("the id is not of the form word.word")
    if r.page != page.id:
        out.append(f"page is {r.page!r} but the row is listed on {page.id!r}")
    if r.scope not in model.SCOPES:
        out.append(f"unknown scope {r.scope!r}")
    if r.kind not in model.KINDS:
        out.append(f"unknown kind {r.kind!r}")
    if r.effect not in model.EFFECTS:
        out.append(f"unknown effect {r.effect!r}")
    if not r.name or not r.hint:
        out.append("no name or no sentence")
    if r.kind == model.DOOR:
        if r.run is None:
            out.append("a door without run")
        if r.store is not None:
            out.append("a door with a store")
    elif r.store is None:
        out.append("no store")
    if r.kind == model.CHOICE:
        values = [v for v, _label in r.choice_list()]
        if not values or len(values) != len({(type(v), v) for v in values}):
            out.append("choices missing or repeated")
    if r.low is not None and r.high is not None and r.low > r.high:
        out.append("low is above high")
    if r.twin:
        twin = by_id.get(r.twin)
        if r.scope != model.PROJECT or twin is None or twin.scope != model.PC:
            out.append(f"twin {r.twin!r} must be a program row, named by a project row")
    s = r.store
    if s is not None:
        if s.rebound:
            out.append("its store is shared with another row")
        if (s.type == "project") != (r.scope == model.PROJECT):
            out.append("a project row and only a project row uses store.project")
        if s.key:
            other = seen_keys.setdefault(s.key, r.id)
            if other != r.id:
                out.append(f"writes the same setting as {other}")
        if s.type == "plain" and s.kind != r.kind:
            out.append("the plain store's kind differs from the row's")
        if r.scope == model.PC and s.available():
            default = s.default()
            if default is not None and not store._check(r, store._coerce(r, default), False)[0]:
                out.append(f"the default {default!r} is not a value of the row")
    if r.portable:
        if r.scope != model.PC:
            out.append("a project row cannot be in the office file")
        if r.kind in (model.FOLDER, model.DOOR):
            out.append(f"a row of kind {r.kind} cannot be in the office file")
        if s is None or not s.key:
            out.append("a row of the office file must name its settings key")
        elif DENIED_KEY.search(s.key) and not (s.key in SAFE_KEYS and r.kind in (model.BOOL, model.CHOICE)):
            out.append(f"its settings key {s.key!r} may not be in the office file")
    return out
