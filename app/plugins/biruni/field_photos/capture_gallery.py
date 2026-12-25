"""The template gallery: the ready templates and the office templates as cards, with search and a details pane.

Frozen API (other screens build on it): `TemplateGallery(mode="manage"|"pick", settings_dir=None, entries_fn=None)`,
signals `picked(id)`, `currentChanged(id)`, `useRequested(id)`, `editRequested(id)`, and `current()`, `reload()`, `select(id)`.

Two sections, no categories (there are only a few ready templates): «القوالب الجاهزة» (the built-ins, read-only,
offered as «تخصيص نسخة») and «قوالبي» (office templates and office versions of a built-in). In `manage` mode the
selected card also has a details pane (contents outline, live phone preview) and a menu: use, edit, duplicate, export,
version history, delete; the toolbar adds «استيراد» and «قالب جديد». The gallery changes the library itself for the
actions that need no editor (duplicate, import, export, delete, restore) and tells the host with `libraryChanged`;
`editRequested(id)` and `newRequested` are for the host to open the editor.

This module also holds what the editor shares with it: the preview slot (only one live phone preview may be showing
at a time, because there is a single helper process), the read-only contents outline, the row icons and details,
and the version-history dialog."""
import json
import os
import time
import weakref

from qgis.PyQt.QtCore import QSize, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QKeySequence, QShortcut
from qgis.PyQt.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                                 QLabel, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QScrollArea,
                                 QSplitter, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import icons
from ..i18n import is_rtl, tr
from ..search_text import matches
from . import capture_library
from .capture_ui import (CardFrame, Chip, EmptyState, FlowGrid, IconBadge, MoreButton, SearchBox, lri, qss, tokens)
from ..safe_text import shown as safe_shown

CARD_SIZE = (260, 168)

# ---- icons and row details shared with the editor ------------------------------------------------------------------
KIND_ICON = {"job": "forms", "section": "section", "repeat": "stack-2", "photo": "photo"}
TYPE_ICON = {"text": "abc", "number": "number", "integer": "number", "choice": "circle-dot", "multi": "list-check",
             "yesno": "checks", "date": "calendar", "barcode": "scan", "time": "clock-hour-4", "longtext": "notes",
             "info": "info-circle"}


def ic(name, color, fallback="info-circle", soft=False):
    """A Tabler icon in a colour; a missing file falls back to a plain one so a row never lacks its picture."""
    return icons.icon(name if icons.exists(name) else fallback, color, soft=soft)


def node_kind(node):
    if node.get("repeat"):
        return "repeat"
    ph = node.get("photos")
    return "photo" if ph and ph[1] > 0 else "section"


def photos_text(ph):
    if not ph or ph[1] <= 0:
        return ""
    if ph[0] == ph[1]:
        return tr("{n} photos").format(n=ph[1]) if ph[1] != 1 else tr("1 photo")
    return tr("{a} to {b} photos").format(a=ph[0], b=ph[1])


def node_detail(node):
    """The small dim text beside an item: repetition and photo range."""
    bits = []
    rep = node.get("repeat")
    if rep:
        bits.append(tr("{a} to {b} times").format(a=rep["min"], b=rep["max"]))
    pt = photos_text(node.get("photos"))
    if pt:
        bits.append(pt)
    if not node.get("req", True):
        bits.append(tr("optional"))
    return "  ·  ".join(bits)


def question_detail(q, names):
    bits = [names.get(q["type"], q["type"])]
    if q.get("req"):
        bits.append(tr("required"))
    return "  ·  ".join(bits)


# ---- one live preview at a time -------------------------------------------------------------------------------------
_slot = {"owner": None, "lost": None}


def claim_preview(owner, on_lost):
    """`owner` is about to show the live phone preview: whoever had it is told to let go (there is one helper process)."""
    prev = _slot["lost"]
    if prev is not None and _slot["owner"] is not None and _slot["owner"]() is not owner:
        cb = prev()
        if cb is not None:
            cb()
    _slot["owner"] = weakref.ref(owner)
    _slot["lost"] = weakref.WeakMethod(on_lost)


def release_preview(owner):
    if _slot["owner"] is not None and _slot["owner"]() is owner:
        _slot["owner"] = _slot["lost"] = None


def preview_owner():
    return _slot["owner"]() if _slot["owner"] is not None else None


def make_preview_panel(parent=None):
    """The live phone preview panel, or None when the module cannot load (the caller shows its own note)."""
    try:
        from .phone_preview import PhonePreviewPanel

        return PhonePreviewPanel(parent)
    except Exception:  # noqa: BLE001 - no preview must never break the screen
        return None


# ---- the read-only outline ------------------------------------------------------------------------------------------
class ContentsTree(QTreeWidget):
    """A read-only outline of a schema: the job data, then the items with their questions and photo counts."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(2)
        self.setHeaderHidden(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setIndentation(16)
        self.setRootIsDecorated(True)
        self.setUniformRowHeights(True)
        self.setIconSize(QSize(16, 16))
        self.header().setStretchLastSection(False)
        # the name is never squeezed away by a long detail: the name takes what it needs, the detail takes the rest
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.setObjectName("CapContents")

    def set_schema(self, schema):
        from .capture_editdoc import type_names

        t = tokens(self)
        names = dict(type_names())
        dim = QColor(t["text_dim"])
        self.clear()

        def row(parent, text, icon, detail):
            it = QTreeWidgetItem(parent, [text, detail])
            it.setIcon(0, ic(icon, t["icon"]))
            it.setForeground(1, dim)
            return it

        def add_questions(parent, qs):
            for q in qs or ():
                row(parent, q["label"], TYPE_ICON.get(q["type"], "abc"), question_detail(q, names))

        def add_nodes(parent, nodes):
            for n in nodes or ():
                it = row(parent, n["label"], KIND_ICON[node_kind(n)], node_detail(n))
                add_questions(it, n.get("q"))
                add_nodes(it, n.get("nodes"))

        if schema.get("job"):
            job = row(self, tr("Job data (filled in at the office)"), KIND_ICON["job"], "")
            add_questions(job, schema["job"])
        add_nodes(self, schema.get("nodes"))
        self.expandAll()


# ---- comparing two versions in words ------------------------------------------------------------------------------

def _field_names():
    return {"label": tr("name"), "req": tr("required"), "repeat": tr("repetition"), "photos": tr("photos"),
            "gps": tr("GPS rule"), "hint": tr("help text"), "shot": tr("photo guidance"), "if": tr("condition"),
            "type": tr("type"), "choices": tr("choices"), "min": tr("minimum"), "max": tr("maximum"),
            "title": tr("names the item"), "unit": tr("unit"), "dec": tr("decimal places"), "def": tr("default value"),
            "len": tr("text length"), "pat": tr("text pattern"), "other": tr("free-text choice"), "keep": tr("kept value")}


def _fmt(v):
    if v is None:
        return tr("none")
    if v is True:
        return tr("yes")
    if v is False:
        return tr("no")
    if isinstance(v, (list, tuple)) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v):
        return f"{v[0]}–{v[1]}"
    if isinstance(v, (list, tuple)) and all(isinstance(x, str) for x in v):
        return tr(", ").join(v) or tr("none")
    if isinstance(v, (dict, list, tuple)):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))[:48]
    return str(v)


def diff_lines(a, b):
    """The changes from schema `a` to schema `b` in plain language: [(kind, text)], kind added/removed/changed/moved."""
    from .capture import clean_schema

    a, b = clean_schema(a), clean_schema(b)
    nlabel, qlabel = {}, {}

    def collect(s):
        def walk(nodes):
            for n in nodes or ():
                nlabel[n["id"]] = n["label"]
                for q in n.get("q") or ():
                    qlabel[f"{n['id']}.{q['name']}"] = q["label"]
                walk(n.get("nodes"))
        for q in s.get("job") or ():
            qlabel[f".{q['name']}"] = q["label"]
        walk(s.get("nodes"))
    collect(a)
    collect(b)
    fields = _field_names()
    out = []
    for d in capture_library.diff(a, b):
        what, kind, did, field = d["what"], d["kind"], d["id"], d["field"]
        if what == "setting":
            text = {"title": tr("The title changed from «{old}» to «{new}»").format(old=_fmt(d["old"]), new=_fmt(d["new"])),
                    "gps": tr("The template-wide GPS rule changed"),
                    "ui": tr("The page-by-page mode changed")}.get(field, field)
        elif what == "node":
            label = nlabel.get(did, did)
            if kind == "added":
                text = tr("Item «{label}» was added").format(label=label)
            elif kind == "removed":
                text = tr("Item «{label}» was removed").format(label=label)
            elif kind == "moved":
                text = tr("Item «{label}» was moved").format(label=label)
            else:
                text = tr("«{label}»: {field} changed from {old} to {new}").format(
                    label=label, field=fields.get(field, field), old=_fmt(d["old"]), new=_fmt(d["new"]))
        else:
            label = qlabel.get(did, did)
            nid = did.split(".", 1)[0]
            where = nlabel.get(nid) if nid else tr("Job data")
            if kind == "added":
                text = tr("Question «{label}» was added to «{where}»").format(label=label, where=where)
            elif kind == "removed":
                text = tr("Question «{label}» was removed from «{where}»").format(label=label, where=where)
            elif kind == "moved":
                text = tr("Question «{label}» was moved").format(label=label)
            else:
                text = tr("«{label}»: {field} changed from {old} to {new}").format(
                    label=label, field=fields.get(field, field), old=_fmt(d["old"]), new=_fmt(d["new"]))
        out.append((kind, text))
    return out


def _when(ms):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(int(ms) / 1000))
    except (OverflowError, OSError, ValueError):
        return ""


# ---- version history -----------------------------------------------------------------------------------------------
class HistoryDialog(QDialog):
    """Saved versions of one template: view one, compare it with the current or the previous version, restore it.
    `restored(schema)` is emitted after a version was made current again."""

    restored = pyqtSignal(object)

    def __init__(self, sid, settings_dir=None, parent=None):
        super().__init__(parent)
        self.sid = sid
        self._settings_dir = settings_dir
        self.may_restore = None      # the editor's question about its unsaved changes
        self.setObjectName("CapHistory")
        self.setWindowTitle(tr("Version history"))
        self.resize(900, 560)
        self.setStyleSheet(qss(tokens(self), "CapHistory"))
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        self.heading = QLabel("")
        self.heading.setObjectName("Title")
        v.addWidget(self.heading)
        self.body = QSplitter()
        self.list = QListWidget()
        self.list.setMinimumWidth(240)
        self.list.currentRowChanged.connect(self._show)
        self.body.addWidget(self.list)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.contents = ContentsTree()
        self.tabs.addTab(self.contents, tr("Contents"))
        cmp_page = QWidget()
        cl = QVBoxLayout(cmp_page)
        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Compare with")))
        self.compare = QComboBox()
        self.compare.addItem(tr("the current version"), "current")
        self.compare.addItem(tr("the version before it"), "previous")
        self.compare.currentIndexChanged.connect(lambda _i: self._show(self.list.currentRow()))
        row.addWidget(self.compare)
        row.addStretch(1)
        cl.addLayout(row)
        self.changes = QListWidget()
        self.changes.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.changes.setWordWrap(True)
        cl.addWidget(self.changes, 1)
        self.tabs.addTab(cmp_page, tr("Changes"))
        rl.addWidget(self.tabs, 1)
        self.body.addWidget(right)
        self.body.setStretchFactor(1, 1)
        v.addWidget(self.body, 1)
        self.empty = EmptyState("history", tr("No saved versions yet"),
                                tr("A version is kept every time the template is saved."))
        v.addWidget(self.empty, 1)
        bar = QHBoxLayout()
        bar.addStretch(1)
        self.restore_btn = QPushButton(tr("Restore this version"))
        self.restore_btn.setObjectName("Primary")
        self.restore_btn.setIcon(ic("history", tokens(self)["accent_text"]))
        self.restore_btn.clicked.connect(self._restore)
        self.close_btn = QPushButton(tr("Close"))
        self.close_btn.clicked.connect(self.reject)
        bar.addWidget(self.close_btn)
        bar.addWidget(self.restore_btn)
        v.addLayout(bar)
        self.reload()

    def reload(self):
        self.revs = capture_library.history(self.sid, self._settings_dir)
        self.list.clear()
        has = bool(self.revs)
        self.body.setVisible(has)
        self.empty.setVisible(not has)
        self.restore_btn.setVisible(has)
        self.heading.setText(tr("Versions of this template") if has else tr("Version history"))
        for e in self.revs:
            it = QListWidgetItem(tr("Version {n}").format(n=e["rev"]) + (("  ·  " + tr("current")) if e["current"] else "")
                                 + "\n" + _when(e["updated"]) + (("  ·  " + e["note"]) if e["note"] else ""))
            it.setData(Qt.ItemDataRole.UserRole, e["rev"])
            self.list.addItem(it)
        if has:
            self.list.setCurrentRow(0)

    def selected_rev(self):
        it = self.list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it is not None else None

    def _schema(self, rev):
        return capture_library.history_schema(self.sid, rev, self._settings_dir)[0]

    def _show(self, row):
        self.changes.clear()
        if row < 0 or row >= len(self.revs):
            self.contents.clear()
            self.restore_btn.setEnabled(False)
            return
        e = self.revs[row]
        s = self._schema(e["rev"])
        self.contents.set_schema(s)
        self.restore_btn.setEnabled(not e["current"])
        if self.compare.currentData() == "previous":
            other = self.revs[row + 1] if row + 1 < len(self.revs) else None
            a, b = (self._schema(other["rev"]), s) if other else (None, None)
        else:
            cur = next((x for x in self.revs if x["current"]), self.revs[0])
            a, b = (s, self._schema(cur["rev"])) if cur["rev"] != e["rev"] else (None, None)
        lines = diff_lines(a, b) if a is not None else []
        if not lines:
            self.changes.addItem(tr("No differences") if a is not None else tr("Nothing to compare with"))
        t = tokens(self)
        for kind, text in lines:
            it = QListWidgetItem(ic({"added": "plus", "removed": "x", "moved": "arrows-move-vertical"}.get(kind, "pencil"),
                                    t["ok"] if kind == "added" else t["err"] if kind == "removed" else t["icon"]), text)
            self.changes.addItem(it)

    def _restore(self):
        rev = self.selected_rev()
        if rev is None or (self.may_restore is not None and not self.may_restore()):
            return
        try:
            s = capture_library.restore(self.sid, rev, self._settings_dir)
        except (KeyError, OSError, ValueError) as err:
            QMessageBox.warning(self, tr("Version history"), tr("The version could not be restored: {e}").format(e=err))
            return
        self.reload()
        self.restored.emit(s)


# ---- cards ----------------------------------------------------------------------------------------------------------

def _source_chip(entry):
    src = entry["source"]
    if src == "builtin":
        return tr("Built-in"), "neutral"
    if src == "modified":
        return tr("Built-in, edited"), "accent"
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
        self.setToolTip(safe_shown(entry["title"]))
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
        self.title = QLabel(safe_shown(entry["title"]))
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


class _Section(QWidget):
    """A heading with a count and the grid of its cards (or a hint when it has none)."""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        row = QHBoxLayout()
        self.title = QLabel(safe_shown(title))
        self.title.setObjectName("Title")
        self.count = QLabel("")
        self.count.setObjectName("Hint")
        row.addWidget(self.title)
        row.addWidget(self.count)
        row.addStretch(1)
        v.addLayout(row)
        self.hint = QLabel("")
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        self.hint.setVisible(False)
        v.addWidget(self.hint)
        self.grid = FlowGrid(cell=CARD_SIZE, spacing=12)
        v.addWidget(self.grid)


# ---- the gallery ------------------------------------------------------------------------------------------------------
class TemplateGallery(QWidget):
    """Template cards with a search box. `mode="pick"` selects a template for a new job; `"manage"` is the
    Templates tab (details pane, card menu, import and new). `details` (default: manage only) shows the details pane."""

    picked = pyqtSignal(str)
    currentChanged = pyqtSignal(str)  # the selected id after a click, a key or select(); "" when nothing is selected
    useRequested = pyqtSignal(str)
    editRequested = pyqtSignal(str)
    newRequested = pyqtSignal()
    libraryChanged = pyqtSignal()

    def __init__(self, mode="manage", settings_dir=None, entries_fn=None, parent=None, details=None):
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
        self._applied_tokens = None
        self._preview = None
        self.setObjectName("CapGallery")
        manage = mode == "manage"
        with_details = manage if details is None else bool(details)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter()
        self.split.setChildrenCollapsible(False)
        outer.addWidget(self.split)

        left = QWidget()
        v = QVBoxLayout(left)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        bar = QHBoxLayout()
        self.search = SearchBox(tr("Search templates"))
        self.search.changed.connect(self.setFilter)
        bar.addWidget(self.search, 1)
        self.import_btn = self.new_btn = None
        if manage:
            self.import_btn = QPushButton(tr("Import…"))
            self.import_btn.setIcon(ic("file-import", tokens(self)["icon"]))
            self.import_btn.clicked.connect(self.import_template)
            self.new_btn = QPushButton(tr("New template"))
            self.new_btn.setObjectName("Primary")
            self.new_btn.setIcon(ic("plus", tokens(self)["accent_text"]))
            self.new_btn.clicked.connect(self.newRequested)
            bar.addWidget(self.import_btn)
            bar.addWidget(self.new_btn)
            QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)
        v.addLayout(bar)

        self.ready = _Section(tr("Built-in templates"))
        self.mine = _Section(tr("My templates"))
        self.grid = self.ready.grid  # the first grid (older code and tests ask for `grid`)
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 4, 4, 4)
        hl.setSpacing(18)
        hl.addWidget(self.ready)
        hl.addWidget(self.mine)
        hl.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setWidget(holder)
        v.addWidget(self.scroll, 1)
        self.empty = EmptyState("search", tr("No templates match"), tr("Try another word."))
        self.empty.setVisible(False)
        v.addWidget(self.empty, 1)
        self.split.addWidget(left)

        self.detail = None
        if with_details:
            self._build_details()
            self.split.addWidget(self.detail)
            self.split.setStretchFactor(0, 1)
            self.split.setSizes([700, 340])
        self._restyle()
        self.reload()

    # -- look ------------------------------------------------------------------------------------------------------
    def _restyle(self):
        t = tokens(self)
        if t != self._applied_tokens:
            self._applied_tokens = t
            self.setStyleSheet(qss(t, "CapGallery") + f"""
#CapGallery QFrame#CapDetail {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 10px; }}
#CapGallery QTreeWidget, #CapGallery QListWidget {{ background: transparent; border: none; }}
#CapGallery QTabWidget::pane {{ border: none; border-top: 1px solid {t['border']}; }}
""")

    def showEvent(self, e):  # noqa: N802
        self._restyle()
        super().showEvent(e)

    def hideEvent(self, e):  # noqa: N802
        self._lose_preview()
        super().hideEvent(e)

    # -- the details pane ------------------------------------------------------------------------------------------
    def _build_details(self):
        self.detail = QFrame()
        self.detail.setObjectName("CapDetail")
        self.detail.setMinimumWidth(300)
        v = QVBoxLayout(self.detail)
        v.setContentsMargins(14, 14, 14, 14)
        v.setSpacing(8)
        head = QHBoxLayout()
        self.d_badge = IconBadge("template", 40)
        head.addWidget(self.d_badge)
        col = QVBoxLayout()
        self.d_title = QLabel("")
        self.d_title.setObjectName("Title")
        self.d_title.setWordWrap(True)
        self.d_sub = QLabel("")
        self.d_sub.setObjectName("Hint")
        self.d_sub.setWordWrap(True)
        col.addWidget(self.d_title)
        col.addWidget(self.d_sub)
        head.addLayout(col, 1)
        v.addLayout(head)
        self.d_desc = QLabel("")
        self.d_desc.setWordWrap(True)
        v.addWidget(self.d_desc)
        self.d_features = QLabel("")
        self.d_features.setObjectName("Hint")
        self.d_features.setWordWrap(True)
        v.addWidget(self.d_features)
        self.tabs = QTabWidget()
        self.d_contents = ContentsTree()
        self.tabs.addTab(self.d_contents, tr("Contents"))
        self.preview_host = QWidget()
        pl = QVBoxLayout(self.preview_host)
        pl.setContentsMargins(0, 6, 0, 0)
        self.preview_layout = pl
        self.tabs.addTab(self.preview_host, tr("Phone preview"))
        self.tabs.currentChanged.connect(self._tab_changed)
        v.addWidget(self.tabs, 1)
        row = QHBoxLayout()
        self.use_btn = QPushButton(tr("Use in a new job"))
        self.use_btn.setObjectName("Primary")
        self.use_btn.clicked.connect(lambda: self._emit_for_current(self.useRequested))
        self.edit_btn = QPushButton(tr("Customise a copy"))
        self.edit_btn.clicked.connect(lambda: self._emit_for_current(self.editRequested))
        self.d_more = MoreButton()
        row.addWidget(self.use_btn)
        row.addWidget(self.edit_btn)
        row.addWidget(self.d_more)
        v.addLayout(row)
        self._fill_details()

    def _emit_for_current(self, sig):
        if self.current():
            sig.emit(self.current())

    def _fill_details(self):
        if self.detail is None:
            return
        e = self.entry()
        self.detail.setEnabled(e is not None)
        if e is None:
            self.d_title.setText(tr("Select a template"))
            self.d_sub.setText(tr("Its contents and a phone preview appear here."))
            self.d_desc.setText("")
            self.d_features.setText("")
            self.d_contents.clear()
            self.d_more.clearActions()
            self.use_btn.setEnabled(False)
            self.edit_btn.setEnabled(False)
            return
        self.use_btn.setEnabled(True)
        self.edit_btn.setEnabled(True)
        self.d_badge.setName(e["meta"].get("icon") or "template")
        self.d_title.setText(safe_shown(e["title"]))
        text, _kind = _source_chip(e)
        self.d_sub.setText(text + "  ·  " + lri(f"{e['id']}@{e['rev']}") if e["source"] != "builtin" else text)
        self.d_desc.setText(safe_shown(e["meta"].get("desc", "")))
        self.d_desc.setVisible(bool(e["meta"].get("desc")))
        self.d_features.setText("")
        self.edit_btn.setText(tr("Customise a copy") if e["builtin"] else tr("Edit"))
        self.d_contents.set_schema(e["schema"])
        self._fill_menu(self.d_more, e)
        if self.tabs.currentIndex() == 1:
            self._push_preview()

    def _tab_changed(self, i):
        if i == 1:
            self._ensure_preview()
            self._push_preview()
        else:
            release_preview(self)

    def _ensure_preview(self):
        claim_preview(self, self._lose_preview)
        if self._preview is None:
            self._preview = make_preview_panel(self.preview_host)
            if self._preview is None:
                lab = QLabel(tr("Live preview is not available on this computer."))
                lab.setWordWrap(True)
                lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.preview_layout.addWidget(lab)
            else:
                self.preview_layout.addWidget(self._preview)

    def _push_preview(self):
        e = self.entry()
        if self._preview is not None and e is not None:
            self._preview.set_theme(tokens(self)["dark"])
            self._preview.set_schema(e["schema"])

    def _lose_preview(self):
        """Another screen takes the live preview (or this one is hidden): go back to the contents tab."""
        if self.detail is not None and self.tabs.currentIndex() == 1:
            self.tabs.setCurrentIndex(0)
        release_preview(self)

    # -- the menu --------------------------------------------------------------------------------------------------
    def _fill_menu(self, more, e):
        """Menu of a template: use, edit or customise, then duplicate, export, history, delete."""
        sid = e["id"]
        more.clearActions()
        more.add(tr("Use in a new job"), lambda: self.useRequested.emit(sid), "plus")
        more.add(tr("Edit") if e["source"] != "builtin" else tr("Customise a copy"), lambda: self.editRequested.emit(sid), "template")
        if self.mode != "manage":
            return
        more.add(tr("Duplicate"), lambda: self.duplicate_template(sid), "copy")
        more.add(tr("Export…"), lambda: self.export_template(sid), "file-export")
        more.add(tr("Version history…"), lambda: self.show_history(sid), "history")
        if e["source"] != "builtin":
            more.add(tr("Restore the original built-in version") if e["source"] == "modified" else tr("Delete"),
                     lambda: self.delete_template(sid), "trash", danger=True, separator_before=True)

    # -- data ------------------------------------------------------------------------------------------------------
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
        self._filter = (text or "").strip()
        self._rebuild()
        if self._selected not in self._cards:
            self._selected = None
            self.currentChanged.emit("")
            self._fill_details()

    def _matches(self, e):
        if not self._filter:
            return True
        return matches(self._filter, e["title"], e["id"], e["meta"].get("desc", ""), " ".join(e["meta"].get("tags", ())))

    def _rebuild(self):
        self.ready.grid.clear()
        self.mine.grid.clear()
        self._cards = {}
        shown = [e for e in self._entries if self._matches(e)]
        counts = {"ready": 0, "mine": 0}
        for e in shown:
            card = TemplateCard(e, with_menu=self.mode == "manage")
            card.clicked.connect(lambda sid=e["id"]: self.select(sid))
            card.activated.connect(lambda sid=e["id"]: self._activate(sid))
            card.menuRequested.connect(lambda pos, c=card: c.more.menu().popup(pos) if c.more is not None else None)
            if card.more is not None:
                self._fill_menu(card.more, e)
            self._cards[e["id"]] = card
            key = "ready" if e["source"] == "builtin" else "mine"
            counts[key] += 1
            (self.ready if key == "ready" else self.mine).grid.addCard(card)
        manage_hint = self.mode == "manage" and not self._filter and not counts["mine"]
        self.ready.setVisible(bool(counts["ready"]))
        self.ready.count.setText(lri(str(counts["ready"])))
        self.mine.setVisible(bool(counts["mine"]) or manage_hint)
        self.mine.count.setText(lri(str(counts["mine"])) if counts["mine"] else "")
        self.mine.hint.setVisible(manage_hint)
        self.mine.hint.setText(tr("Templates you create, customise or import appear here."))
        self.mine.grid.setVisible(bool(counts["mine"]))
        has = bool(self._cards)
        self.scroll.setVisible(has)
        self.empty.setVisible(not has)
        if self._selected in self._cards:
            self._cards[self._selected].setSelected(True)

    # -- selection -------------------------------------------------------------------------------------------------
    def current(self):
        """The id of the selected template, or None."""
        return self._selected if self._selected in self._cards else None

    def select(self, sid):
        """Select a template card by id (None clears the selection)."""
        for k, c in self._cards.items():
            c.setSelected(k == sid)
        was = self._selected
        self._selected = sid if sid in self._cards else None
        if self._selected != was:
            self.currentChanged.emit(self._selected or "")
        if self._selected is not None:
            self.scroll.ensureWidgetVisible(self._cards[self._selected])
        self._fill_details()

    def entry(self, sid=None):
        sid = sid or self.current()
        return next((e for e in self._entries if e["id"] == sid), None)

    def _activate(self, sid):
        self.select(sid)
        (self.picked if self.mode == "pick" else self.useRequested).emit(sid)

    def card_ids(self):
        """Ids of the cards shown now, in library order (ready templates first)."""
        return [e["id"] for e in self._entries if e["id"] in self._cards]

    def section_ids(self):
        """{'ready': [...], 'mine': [...]}: which section each shown card is in."""
        return {"ready": [e["id"] for e in self._entries if e["id"] in self._cards and e["source"] == "builtin"],
                "mine": [e["id"] for e in self._entries if e["id"] in self._cards and e["source"] != "builtin"]}

    # -- library actions (manage mode) ---------------------------------------------------------------------------
    def _confirm(self, title, text):
        return QMessageBox.question(self, title, text) == QMessageBox.StandardButton.Yes

    def _warn(self, text):
        QMessageBox.warning(self, tr("Templates"), text)

    def _save_path(self, default):
        return QFileDialog.getSaveFileName(self, tr("Export capture template"), default, "JSON (*.json)")[0]

    def _open_path(self):
        return QFileDialog.getOpenFileName(self, tr("Import capture template"), "", "JSON (*.json)")[0]

    def _changed(self, select=None):
        self.reload()
        if select:
            self.select(select)
        self.libraryChanged.emit()

    def duplicate_template(self, sid):
        try:
            e = capture_library.duplicate(sid, settings_dir=self._settings_dir)
        except (KeyError, OSError, ValueError) as err:
            self._warn(tr("The template could not be duplicated: {e}").format(e=err))
            return None
        self._changed(e["id"])
        return e["id"]

    def export_template(self, sid, path=None):
        e = self.entry(sid)
        if e is None:
            return None
        path = path or self._save_path(f"{sid}.json")
        if not path:
            return None
        try:
            capture_library.export_template(sid, path, self._settings_dir)
        except (KeyError, OSError, ValueError) as err:
            self._warn(tr("The template could not be exported: {e}").format(e=err))
            return None
        return path

    def import_template(self, path=None):
        path = path or self._open_path()
        if not path:
            return None
        try:
            e = capture_library.import_template(self._template_from_file(path), settings_dir=self._settings_dir)
        except (OSError, ValueError) as err:
            self._warn(tr("The template could not be imported: {e}").format(e=err))
            return None
        self._changed(e["id"])
        return e["id"]

    @staticmethod
    def _template_from_file(path):
        """The template inside a file: a template file as it is, or the frozen schema of a job file (job.json)."""
        if os.path.getsize(path) > capture_library.IMPORT_MAX_BYTES:
            raise ValueError("file too large")
        with open(path, encoding="utf-8-sig") as f:
            raw = json.load(f)
        if isinstance(raw, dict) and raw.get("biruni_job") and isinstance(raw.get("schema"), dict):
            raw = dict(raw["schema"])
            raw.pop("meta", None)
        if not isinstance(raw, dict):
            raise ValueError("schema must be an object")
        return raw

    def delete_template(self, sid):
        e = self.entry(sid)
        if e is None or e["source"] == "builtin":
            return False
        if e["source"] == "modified":
            ok = self._confirm(tr("Restore the original built-in version"),
                               tr("Return «{title}» to the shipped version? Your changes stay in the version history.").format(title=e["title"]))
        else:
            ok = self._confirm(tr("Delete"), tr("Delete the template «{title}»? Jobs already created keep their own copy.").format(title=e["title"]))
        if not ok:
            return False
        done = capture_library.delete(sid, self._settings_dir)
        self._changed()
        return done

    def show_history(self, sid):
        dlg = HistoryDialog(sid, self._settings_dir, self)
        dlg.restored.connect(lambda _s: self._changed(sid))
        dlg.exec()
        return dlg
