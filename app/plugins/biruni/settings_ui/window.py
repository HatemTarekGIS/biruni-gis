"""The window itself (lane A): header with search, list of pages, and a page of notes, groups and rows.

It is made from ``registry`` alone: no page is named here. Opening it and looking around writes nothing; a change is
written when the user makes it, with one «Undo» for the last one."""
from qgis.core import QgsCoordinateReferenceSystem, QgsProject
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QIcon, QKeySequence, QShortcut
from qgis.PyQt.QtWidgets import (QFrame, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QScrollArea,
                                 QVBoxLayout, QWidget)

from .. import icons, widgets
from ..i18n import tr
from ..project_ui.base import KitDialog, Mark, button, iso, label
from ..ui_kit import dialogs, safe
from ..ui_kit.flow import FlowLayout
from . import changed, engine_options, engine_project, model, notes, office_file, project_rows, registry, rows, search, \
    store, style

PROJECT_PAGE = "project"        # «هذا المشروع»: every project row in one list
CHANGED_PAGE = "changed"
SEARCH_PAGE = "search"
WIDTH, HEIGHT = 1180, 680


def _plain(text, name, wrap=True):
    lab = label("", name, wrap)
    lab.setTextFormat(Qt.TextFormat.PlainText)
    lab.setText(text)
    return lab


def _nav_icon(name, ink):
    """The same drawing when its row is chosen: Qt would otherwise tint it away on the light highlight."""
    drawing = icons.icon(name, ink).pixmap(QSize(36, 36))
    out = QIcon()
    out.addPixmap(drawing, QIcon.Mode.Normal)
    out.addPixmap(drawing, QIcon.Mode.Selected)
    return out


class Window(KitDialog):
    def __init__(self, plugin, parent=None):
        super().__init__(plugin, "BiruniSettings", tr("Settings"), "", "", parent, width=980)
        self.header.hide()
        self.current = ""
        self.row_widgets = []           # the RowWidgets of the page shown
        self._before_search = ""
        self._index = None
        self._undo = None               # (row id, what it held) of the last change
        self._restart = set()
        self._later = safe.Deferred(self)
        self._finder = safe.Deferred(self)
        self._marks = safe.Deferred(self)       # its own timer: a long delay must not hold a refresh back
        self._pages = registry.pages()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        self._build_head()
        self._build_body()
        self._build_foot()
        QShortcut(QKeySequence(QKeySequence.StandardKey.Find), self, self._focus_search)
        self.refresh_theme()
        widgets.rtl_labels(self)
        self.setMinimumSize(980, 480)
        screen = self.screen()
        room = screen.availableGeometry() if screen is not None else None
        self.resize(min(WIDTH, room.width() - 16) if room else WIDTH,
                    min(HEIGHT, dialogs.screen_room(self)) if room else HEIGHT)

    # ---- the frame ---------------------------------------------------------------------------------------------
    def _build_head(self):
        head = QFrame()
        head.setObjectName("SHead")
        lay = QHBoxLayout(head)
        lay.setContentsMargins(16, 9, 16, 9)
        lay.setSpacing(10)
        lay.addWidget(label(tr("Settings"), "SHeadTitle", wrap=False))
        self.search_field = QLineEdit()
        self.search_field.setObjectName("SSearch")
        self.search_field.setPlaceholderText(tr("Search the settings: units, snapping, proxy…"))
        self.search_field.setClearButtonEnabled(True)
        self.search_field.setMinimumWidth(220)
        self.search_field.setMaximumWidth(360)
        self.search_field.textChanged.connect(self._typed)
        lay.addWidget(self.search_field, 1)
        lay.addStretch(1)
        self.changed_button = button("", "Secondary", self._show_changed)
        self.export_button = button(tr("Export office settings"), "Secondary", self._export)
        self.import_button = button(tr("Import"), "Secondary", self._import)
        self.import_button.setToolTip(tr("Import office settings"))
        for b in (self.changed_button, self.export_button, self.import_button):
            lay.addWidget(b)
        self.body.addWidget(head)

    def _build_body(self):
        holder = QWidget()
        holder.setObjectName("SBody")
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("SNav")
        self.nav.setFixedWidth(210)
        self.nav.setIconSize(QSize(18, 18))
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.setWordWrap(True)
        self._nav_add(PROJECT_PAGE, tr("This project"), "file-description")
        for page in self._pages:
            self._nav_add(page.id, page.title, page.icon)
        self.nav.currentRowChanged.connect(self._nav_picked)
        lay.addWidget(self.nav)
        side = QFrame()
        side.setObjectName("SSide")
        lay.addWidget(side)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("SScroll")
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay.addWidget(self.scroll, 1)
        self.body.addWidget(holder, 1)

    def _build_foot(self):
        self.status = _plain("", "Hint")
        self.undo_button = button(tr("Undo"), "Secondary", self._undo_last)
        self.undo_button.hide()
        close = button(tr("Close"), "Secondary", self.reject)
        self.footer.addWidget(self.status, 1)
        self.footer.addWidget(self.undo_button)
        self.footer.addWidget(close)
        self.status.setText(tr("A change takes effect at once: there is nothing to confirm."))

    def _nav_add(self, page_id, title, icon):
        item = QListWidgetItem(title)
        item.setData(Qt.ItemDataRole.UserRole, page_id)
        item.setData(Qt.ItemDataRole.UserRole + 1, icon)
        item.setToolTip(title)
        self.nav.addItem(item)

    # ---- pages -------------------------------------------------------------------------------------------------
    def page(self, page_id):
        return next((p for p in self._pages if p.id == page_id), None)

    def page_ids(self):
        return [PROJECT_PAGE] + [p.id for p in self._pages]

    def show_page(self, page_id, row_id=""):
        """A page by its id («project», a page of the registry, «changed»); with ``row_id``, at that row."""
        if row_id and not page_id:
            found = registry.row(row_id)
            page_id = found.page if found else ""
        if page_id not in self.page_ids() + [CHANGED_PAGE]:
            page_id = self._pages[0].id if self._pages else PROJECT_PAGE
        if self.search_field.text():
            self.search_field.blockSignals(True)
            self.search_field.clear()
            self.search_field.blockSignals(False)
        self._open(page_id)
        if row_id:
            self.reveal(row_id)

    def _open(self, page_id):
        self.current = page_id
        ids = self.page_ids()
        self.nav.blockSignals(True)
        if page_id in ids:
            self.nav.setCurrentRow(ids.index(page_id))
        else:
            self.nav.setCurrentRow(-1)
            self.nav.clearSelection()
        self.nav.blockSignals(False)
        self._build_page()

    def reveal(self, row_id):
        widget = self.row_widget(row_id)
        if widget is None:
            return
        self.scroll.widget().layout().activate()
        self.scroll.ensureWidgetVisible(widget, 0, 120)
        widget.setProperty("found", True)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        self._marks.call("_unmark", row_id, delay_ms=1600)

    def _unmark(self, row_id):
        widget = self.row_widget(row_id)
        if widget is not None:
            widget.setProperty("found", False)
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def row_widget(self, row_id):
        return next((w for w in self.row_widgets if w.row_data.id == row_id), None)

    # ---- building a page ---------------------------------------------------------------------------------------
    def _build_page(self):
        self._commit_typed()
        self.row_widgets = []
        self.notes_box = None
        self.reset_page_button = None
        self.empty_label = None
        content = QWidget()
        content.setObjectName("SContent")
        col = QVBoxLayout(content)
        col.setContentsMargins(20, 12, 20, 18)
        col.setSpacing(2)
        self._column = col
        try:
            if self.current == PROJECT_PAGE:
                self._project_page(col)
            elif self.current == CHANGED_PAGE:
                self._changed_page(col)
            elif self.current == SEARCH_PAGE:
                self._search_page(col)
            else:
                self._registry_page(col, self.page(self.current))
        except Exception as exc:  # noqa: BLE001 - a page that cannot be built says so; the others open
            store.log("settings: page " + self.current, exc)
            col.addWidget(_plain(tr("This page could not be shown."), "Problem"))
        col.addStretch(1)
        self.scroll.setWidget(content)          # deletes the page shown before
        self.refresh()
        widgets.rtl_labels(content)
        for b in self.findChildren(type(self.changed_button)):
            b.setAutoDefault(False)             # Enter in a field must not press a button

    def _title(self, col, text, reset=True):
        line = QHBoxLayout()
        line.addWidget(_plain(text, "SPage"), 1)
        if reset:
            self.reset_page_button = button(tr("Reset this page"), "Link", self._reset_page)
            line.addWidget(self.reset_page_button)
        col.addLayout(line)

    def _notes_area(self, col):
        self.notes_box = QVBoxLayout()
        self.notes_box.setSpacing(6)
        self.notes_box.setContentsMargins(0, 6, 0, 4)
        col.addLayout(self.notes_box)

    def _group(self, col, text):
        line = QHBoxLayout()
        line.setContentsMargins(0, 14, 0, 2)
        line.setSpacing(8)
        line.addWidget(_plain(text, "SGroup", wrap=False))
        rule = QFrame()
        rule.setObjectName("SRule")
        line.addWidget(rule, 1)
        col.addLayout(line)

    def _add_rows(self, col, many, show_default=False, heading=None):
        shown = None
        for row in many:
            title = heading(row) if heading else row.group
            if title != shown:
                self._group(col, title)
                shown = title
            try:
                widget = rows.RowWidget(row, show_default=show_default)
                widget.restart_wanted = row.id in self._restart
            except Exception as exc:  # noqa: BLE001 - a row less, never no page
                store.log("settings: row " + row.id, exc)
                continue
            widget.edited.connect(self._edited)
            widget.reset_asked.connect(self._reset_row)
            widget.run_asked.connect(self._run_row)
            widget.goto.connect(self._goto)
            widget.restart_asked.connect(self._restart_now)
            self.row_widgets.append(widget)
            col.addWidget(widget)

    def _engine_buttons(self, col, doors, heading):
        """Buttons that open the engine's windows at a page."""
        self._group(col, heading)
        holder = QWidget()
        flow = FlowLayout(holder, 8, 6)
        flow.setContentsMargins(0, 4, 0, 4)
        for text, window, name in doors:
            b = button(text, "Secondary", self._engine_door)
            b.setProperty("engineWindow", window)
            b.setProperty("enginePage", name)
            flow.addWidget(b)
        col.addWidget(holder)

    def _registry_page(self, col, page):
        self._title(col, page.title)
        self._notes_area(col)
        self._add_rows(col, page.rows)
        program = [d for d in page.engine if d[1] == model.OPTIONS_WINDOW]
        project = [d for d in page.engine if d[1] == model.PROJECT_WINDOW]
        many = len(page.engine) > 8             # the page «advanced»: two lists
        if many:
            if program:
                self._engine_buttons(col, program, tr("The engine's options, page by page"))
            if project:
                self._engine_buttons(col, project, tr("The engine's project properties, page by page"))
        elif page.engine:
            self._engine_buttons(col, page.engine, tr("The engine's full options"))
        if page.engine:
            col.addWidget(_plain(tr("For what this page does not cover. These are the engine's own windows."), "Hint"))

    def _project_page(self, col):
        self._title(col, tr("This project: {name}").format(name=iso(project_rows.title())))
        col.addWidget(_plain(tr("Kept inside the project file, when you save it."), "Hint"))
        self._notes_area(col)
        self._add_rows(col, [r for p in self._pages for r in p.rows if r.scope == model.PROJECT])
        doors = [d for p in self._pages for d in p.engine if d[1] == model.PROJECT_WINDOW]
        unique = list({d[2]: d for d in doors}.values())
        if unique:
            self._engine_buttons(col, unique, tr("The engine's project properties"))

    def _changed_page(self, col):
        self._title(col, tr("What you changed"), reset=False)
        line = QHBoxLayout()
        self.reset_all_button = button(tr("Reset all…"), "Secondary", self._reset_all)
        self.restore_button = button(tr("Undo the last reset or import"), "Secondary", self._restore)
        line.addWidget(self.reset_all_button)
        line.addWidget(self.restore_button)
        line.addStretch(1)
        col.addLayout(line)
        titles = {p.id: p.title for p in self._pages}
        self._add_rows(col, changed.rows_changed(), True, lambda r: titles.get(r.page, ""))
        self.empty_label = _plain(tr("Every setting of this computer is at its default."), "Hint")
        col.addWidget(self.empty_label)
        self.empty_label.setVisible(not self.row_widgets)
        self.restore_button.setVisible(changed.can_undo())
        self.reset_all_button.setEnabled(bool(self.row_widgets or changed.rows_changed(model.PROJECT)))

    def _search_page(self, col):
        query = self.search_field.text()
        if self._index is None:
            self._index = search.Index()
        found, engine = self._index.find(query)
        found = [(row, page) for row, page in found
                 if row.is_available() or row.scope == model.PROJECT or getattr(row, "locked_reason", "")]
        self._title(col, tr("Results for «{text}»").format(text=iso(query.strip())), reset=False)
        order = list(dict.fromkeys(page.id for _r, page in found))
        titles = {p.id: p.title for p in self._pages}
        self._add_rows(col, [row for pid in order for row, page in found if page.id == pid],
                       heading=lambda r: titles.get(r.page, ""))
        if engine:
            self._group(col, tr("Only in the engine's windows"))
            for text, window, name in engine[:8]:
                line = QFrame()
                line.setObjectName("SRow")
                lay = QHBoxLayout(line)
                lay.setContentsMargins(16, 8, 4, 8)
                where = tr("In the engine's full options.") if window == model.OPTIONS_WINDOW \
                    else tr("In the engine's project properties.")
                words = QVBoxLayout()
                words.setSpacing(1)
                words.addWidget(_plain(text, "RowName"))
                words.addWidget(_plain(where, "Hint"))
                lay.addLayout(words, 1)
                b = button(tr("Open"), "Secondary", self._engine_door)
                b.setProperty("engineWindow", window)
                b.setProperty("enginePage", name)
                lay.addWidget(b)
                col.addWidget(line)
        if not found and not engine:
            col.addWidget(_plain(tr("Nothing was found. Try another word, or look in the engine's full options."),
                                 "Hint"))
            line = QHBoxLayout()
            line.addWidget(button(tr("Open the engine's full options"), "Secondary", self._engine_all))
            line.addStretch(1)
            col.addLayout(line)

    # ---- reading again -----------------------------------------------------------------------------------------
    def refresh(self):
        """Every row shown is read again, with the notes and the count of changes. Writes nothing."""
        if self._released or not safe.alive(self):
            return
        locked = project_rows.lock_reason()
        for widget in self.row_widgets:
            try:
                widget.refresh(locked)
            except Exception as exc:  # noqa: BLE001 - that row stays as it was
                store.log("settings: show " + widget.row_data.id, exc)
        self._refresh_notes()
        n = changed.count()
        self.changed_button.setText(tr("What you changed ({n})").format(n=n))
        if self.reset_page_button is not None:
            self.reset_page_button.setVisible(bool(self._page_changes()))

    def _notes_of(self, page_id):
        page = self.page(page_id)
        try:
            project = QgsProject.instance()
            if page is not None and page.notes is not None:
                return page.notes(project)
            return notes.for_page(page_id, project)
        except Exception as exc:  # noqa: BLE001
            store.log("settings: notes of " + page_id, exc)
            return []

    def _refresh_notes(self):
        box = self.notes_box
        if box is None:
            return
        while box.count():
            item = box.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        self.note_actions = []
        for note in self._notes_of(self.current):
            frame = QFrame()
            frame.setObjectName("SNote")
            frame.setProperty("level", note.level)
            lay = QHBoxLayout(frame)
            lay.setContentsMargins(10, 7, 10, 7)
            lay.setSpacing(10)
            mark = Mark("warn" if note.level == "warning" else "info")
            mark.recolor(self.tokens())
            lay.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
            lay.addWidget(_plain(note.text, "NoteText"), 1)
            if note.run is not None and note.label:
                b = button(note.label, "Secondary", self._note_pressed)
                b.setAutoDefault(False)
                b.setProperty("note", len(self.note_actions))
                self.note_actions.append(note)
                lay.addWidget(b)
            widgets.rtl_labels(frame)
            box.addWidget(frame)

    def _soon(self):
        self._later.call("_after_change")

    def _after_change(self):
        if self.current == CHANGED_PAGE:
            # the list itself changes: build it again, at the same place
            at = self.scroll.verticalScrollBar().value()
            self._build_page()
            self.scroll.verticalScrollBar().setValue(at)
        else:
            self.refresh()

    # ---- changing ----------------------------------------------------------------------------------------------
    def _held(self, row):
        """What a row holds now, for «Undo»."""
        read = row.store.read()
        held = {"ok": read.ok, "own": read.own, "value": read.value, "raw": read.raw}
        if row.scope == model.PROJECT and row.kind == model.CRS:
            held["crs"] = QgsCoordinateReferenceSystem(QgsProject.instance().crs())
        return held

    def _announce(self, row, held):
        self._undo = (row.id, held)
        text = tr("«{name}» was changed.").format(name=iso(row.name))
        if row.scope == model.PROJECT:
            text += " " + tr("It is kept in the project when you save it.")
        self.status.setText(text)
        self.undo_button.show()
        if row.effect == model.RESTART:
            self._restart.add(row.id)
            widget = self.row_widget(row.id)
            if widget is not None:
                widget.restart_wanted = True

    def _say(self, text):
        self.status.setText(text)
        self.undo_button.hide()

    def _edited(self, row_id, value):
        row = registry.row(row_id)
        if row is None:
            return
        try:
            if row.scope == model.PROJECT and project_rows.lock_reason():
                self._say(project_rows.lock_reason())
            else:
                held = self._held(row)
                if row.store.write(value):
                    if safe.alive(self):
                        self._announce(row, held)
                else:
                    now = row.store.read()
                    if not (now.ok and store.same(now.value, value)):
                        ok, _v, message = store.validate(row, value)
                        self._say(tr("«{name}» was not changed.").format(name=iso(row.name)) + " "
                                  + ("" if ok else message))
        except Exception as exc:  # noqa: BLE001 - a slot
            store.log("settings: change " + row_id, exc)
            self._say(tr("«{name}» was not changed.").format(name=iso(row.name)))
        if safe.alive(self) and not self._released:
            self._soon()                        # not now: the control that asked is still busy

    def _reset_row(self, row_id):
        row = registry.row(row_id)
        if row is None:
            return
        try:
            held = self._held(row)
            if row.store.reset():
                self._announce(row, held)
        except Exception as exc:  # noqa: BLE001
            store.log("settings: reset " + row_id, exc)
        self._soon()

    def _run_row(self, row_id):
        row = registry.row(row_id)
        if row is None or row.run is None:
            return
        try:
            held = self._held(row) if row.store is not None else None
            row.run(self.plugin, self)
            if self._released or not safe.alive(self) or not self.isVisible() and self._closing:
                return                          # a door that leaves closed this window
            if held is not None:
                now = row.store.read()
                if not store.same(now.value, held["value"]):
                    self._announce(row, held)
        except Exception as exc:  # noqa: BLE001 - a slot
            store.log("settings: door " + row_id, exc)
            self._say(tr("That window could not be opened."))
        if safe.alive(self) and not self._released:
            self._soon()

    def _undo_last(self, _checked=False):
        if self._undo is None:
            return
        row_id, held = self._undo
        self._undo = None
        row = registry.row(row_id)
        try:
            if "crs" in held:
                project_rows.change(lambda project: project.setCrs(held["crs"]))
            else:
                office_file._put_back(row, held)
            self._restart.discard(row_id)
            widget = self.row_widget(row_id)
            if widget is not None:
                widget.restart_wanted = False
            self._say(tr("«{name}» is back as it was.").format(name=iso(row.name)))
        except Exception as exc:  # noqa: BLE001
            store.log("settings: undo " + row_id, exc)
            self._say(tr("«{name}» was not changed.").format(name=iso(row.name)))
        self._soon()

    def _note_pressed(self, _checked=False):
        try:
            note = self.note_actions[int(self.sender().property("note"))]
            note.run(self.plugin, self)
        except Exception as exc:  # noqa: BLE001 - a slot
            store.log("settings: note", exc)
        if safe.alive(self) and not self._released:
            self._soon()

    def _restart_now(self):
        try:
            self.reject()
            self.plugin.restart()
        except Exception as exc:  # noqa: BLE001
            store.log("settings: restart", exc)

    # ---- resets ------------------------------------------------------------------------------------------------
    def _page_changes(self):
        if self.current == PROJECT_PAGE:
            return changed.rows_changed(model.PROJECT)
        page = self.page(self.current)
        if page is None:
            return []
        return changed.rows_changed(model.PC, page.rows) + changed.rows_changed(model.PROJECT, page.rows)

    def confirm_reset(self, program, project):
        """Shows what will change. -> the rows to reset, or [] when cancelled."""
        dialog = changed.ResetDialog(self.plugin, program, project, self)
        return dialog.chosen() if dialogs.run_dialog(dialog) else []

    def _reset_these(self, program, project):
        try:
            chosen = self.confirm_reset(program, project)
            if not chosen or not safe.alive(self):
                return
            n = changed.reset(chosen)
            self._undo = None
            self._say(tr("{n} settings are back to their defaults. Undo is under «What you changed».").format(n=n))
        except Exception as exc:  # noqa: BLE001 - a slot
            store.log("settings: reset several", exc)
        if safe.alive(self) and not self._released:
            self._soon()

    def _reset_page(self, _checked=False):
        self._reset_these(self._page_changes(), [])

    def _reset_all(self, _checked=False):
        self._reset_these(changed.rows_changed(), changed.rows_changed(model.PROJECT))

    def _restore(self, _checked=False):
        try:
            n = changed.undo()
            self._undo = None
            self._say(tr("{n} settings were put back.").format(n=n))
        except Exception as exc:  # noqa: BLE001
            store.log("settings: restore", exc)
        self._soon()

    # ---- the header --------------------------------------------------------------------------------------------
    def _show_changed(self, _checked=False):
        self.show_page(CHANGED_PAGE)

    def _export(self, _checked=False):
        try:
            from . import office_ui

            office_ui.export_dialog(self, self.plugin)
        except Exception as exc:  # noqa: BLE001
            store.log("settings: export", exc)

    def _import(self, _checked=False):
        try:
            from . import office_ui

            if office_ui.import_dialog(self, self.plugin) and safe.alive(self):
                self._undo = None
                self._say(tr("The office settings were applied. Undo is under «What you changed»."))
        except Exception as exc:  # noqa: BLE001
            store.log("settings: import", exc)
        if safe.alive(self) and not self._released:
            self._soon()

    def _nav_picked(self, index):
        ids = self.page_ids()
        if 0 <= index < len(ids):
            self.show_page(ids[index])

    def _focus_search(self):
        self.search_field.setFocus()
        self.search_field.selectAll()

    def _typed(self, _text):
        self._finder.call("_find", delay_ms=150)

    def _find(self):
        query = self.search_field.text().strip()
        if len(query) >= 2:
            if self.current != SEARCH_PAGE:
                self._before_search = self.current
            self._open(SEARCH_PAGE)
        elif self.current == SEARCH_PAGE:
            self._open(self._before_search or PROJECT_PAGE)

    def _goto(self, row_id):
        self._later.call("_go_to_row", row_id)         # the row that asked is about to be deleted

    def _go_to_row(self, row_id):
        self.show_page("", row_id)

    # ---- the engine's windows ----------------------------------------------------------------------------------
    def open_engine(self, window, name=""):
        """The engine's own window above this one; afterwards every row is read again."""
        try:
            if window == model.PROJECT_WINDOW:
                engine_project(name)
            else:
                engine_options(self, name)
        except Exception as exc:  # noqa: BLE001
            store.log("settings: engine window " + name, exc)
        if safe.alive(self) and not self._released:
            self._soon()

    def _engine_door(self, _checked=False):
        b = self.sender()
        if b is not None:
            self.open_engine(str(b.property("engineWindow")), str(b.property("enginePage")))

    def _engine_all(self, _checked=False):
        self.open_engine(model.OPTIONS_WINDOW)

    # ---- theme, keys, closing ----------------------------------------------------------------------------------
    def refresh_theme(self):
        if self._released or not safe.alive(self) or not hasattr(self, "nav"):
            return
        t = self.tokens()
        qss = style.sheet(t, self._name)
        if self.styleSheet() != qss:
            self.setStyleSheet(qss)
        for i in range(self.nav.count()):
            item = self.nav.item(i)
            item.setIcon(_nav_icon(item.data(Qt.ItemDataRole.UserRole + 1), t["icon"]))
        for mark in self.findChildren(Mark):
            mark.recolor(t)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.search_field.text():
            self.search_field.clear()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return                              # a field takes its value itself; no button is pressed
        super().keyPressEvent(event)

    def _commit_typed(self):
        """A value typed and not yet left is taken before its field goes away."""
        for widget in list(self.row_widgets):
            try:
                if safe.alive(widget) and widget.shown and not widget.locked:
                    widget.control.commit()
            except Exception as exc:  # noqa: BLE001
                store.log("settings: typed value", exc)

    def stopped(self):
        self._later.teardown()
        self._finder.teardown()
        self._marks.teardown()

    def done(self, result):
        if not self._released:
            self._commit_typed()
        self._closing = True
        super().done(result)

    _closing = False
