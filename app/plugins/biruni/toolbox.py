"""Biruni toolbox panel: searchable, categorised tools with favourites and
recently used tools, and a description pane - like a geoprocessing pane."""
import html

from qgis.core import QgsApplication, QgsSettings
from qgis.PyQt.QtCore import QDate, QSize, Qt, QTimer
from qgis.PyQt.QtWidgets import (QAbstractItemView, QDockWidget, QHBoxLayout, QLabel, QLineEdit,
                                 QPushButton, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import icons, search_text
from .i18n import format_date, tr
from .toolbox_catalog import CATEGORIES, COMMANDS, LABELS

FAV_KEY = "biruni/toolbox/favorites"
RECENT_KEY = "biruni/toolbox/recent"
RUNS = "runs"             # the category of the last runs, read from the engine's history
RUN_KEY = "run:"
ROLE = Qt.ItemDataRole.UserRole
CATEGORY_ROLE = Qt.ItemDataRole.UserRole + 1


def toolbox_qss(t):
    return f"""
#BiruniToolbox QTreeWidget {{ border: none; background: {t['base']}; }}
#BiruniToolbox QTreeWidget::item {{ padding: 3px 2px; }}
#BiruniToolbox QLineEdit {{ border: 1px solid {t['control_border']}; border-radius: 6px; padding: 5px 8px;
                           background: {t['base']}; }}
#BiruniToolbox QLineEdit:focus {{ border-color: {t['accent']}; }}
#ToolboxInfo {{ background: {t['panel']}; border-top: 1px solid {t['border']}; }}
#ToolboxInfo QLabel {{ color: {t['text']}; }}
#ToolboxRun {{ background: {t['accent']}; color: {t['accent_text']}; border: none; border-radius: 5px;
              padding: 6px 16px; font-weight: 600; }}
#ToolboxRun:hover {{ background: {t['accent_hover']}; }}
#ToolboxRun:disabled {{ background: {t['mid']}; }}
#ToolboxAll {{ border: none; color: {t['accent']}; background: transparent; padding: 4px; }}
"""


class Tool:
    def __init__(self, key, name, help_text, icon_name, english=""):
        self.key, self.name, self.help, self.icon, self.english = key, name, help_text, icon_name, english


class ToolboxDock(QDockWidget):
    def __init__(self, plugin):
        super().__init__(tr("Toolbox"), plugin.iface.mainWindow())
        self.plugin = plugin
        self.setObjectName("BiruniToolbox")
        self.tools = {}
        self._hay = {}           # tool key -> folded search text
        self._runs = []          # the last runs, newest first
        self._runs_stale = False
        self._runs_timer = QTimer(self)      # a run writes to the history twice: read it once, afterwards
        self._runs_timer.setSingleShot(True)
        self._runs_timer.setInterval(800)
        self._runs_timer.timeout.connect(self.refresh_runs)
        self._watch_history()
        body = QWidget()
        body.setObjectName("BiruniToolbox")
        v = QVBoxLayout(body)
        v.setContentsMargins(6, 6, 6, 0)
        v.setSpacing(6)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search tools…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.populate)
        self.search.returnPressed.connect(self._run_first_match)
        v.addWidget(self.search)

        split = QSplitter(Qt.Orientation.Vertical)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIconSize(QSize(18, 18))
        self.tree.setIndentation(14)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.itemActivated.connect(lambda item, _c: self.run(item.data(0, ROLE)))
        self.tree.currentItemChanged.connect(lambda cur, _p: self._describe(cur.data(0, ROLE) if cur else None))
        split.addWidget(self.tree)

        info = QWidget()
        info.setObjectName("ToolboxInfo")
        iv = QVBoxLayout(info)
        iv.setContentsMargins(10, 8, 10, 10)
        self.info_label = QLabel()
        self.info_label.setWordWrap(True)
        self.info_label.setTextFormat(Qt.TextFormat.RichText)
        self.info_label.setAlignment(Qt.AlignmentFlag.AlignTop)
        iv.addWidget(self.info_label, 1)
        row = QHBoxLayout()
        self.fav_btn = QPushButton()
        self.fav_btn.setObjectName("ToolboxAll")
        self.fav_btn.clicked.connect(lambda: self.toggle_favorite(self._current_key()))
        row.addWidget(self.fav_btn)
        row.addStretch(1)
        self.run_btn = QPushButton(tr("Open tool"))
        self.run_btn.setObjectName("ToolboxRun")
        self.run_btn.clicked.connect(lambda: self.run(self._current_key()))
        row.addWidget(self.run_btn)
        iv.addLayout(row)
        split.addWidget(info)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        v.addWidget(split, 1)

        self.ours_btn = QPushButton(tr("Use Biruni's tool window again"))
        self.ours_btn.setObjectName("ToolboxAll")
        self.ours_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ours_btn.clicked.connect(self._use_our_window)
        self.ours_btn.hide()
        v.addWidget(self.ours_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self.all_btn = QPushButton()
        self.all_btn.setObjectName("ToolboxAll")
        self.all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.all_btn.clicked.connect(self._show_qgis_toolbox)
        v.addWidget(self.all_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.setWidget(body)
        self.setMinimumWidth(280)

    # ---- data ------------------------------------------------------------
    def load(self):
        reg = QgsApplication.processingRegistry()
        self.tools = {}
        self._hay = {}
        for _key, _title, icon_name, entries in CATEGORIES:
            for e in entries:
                if e in self.tools:
                    continue
                if e.startswith("cmd:"):
                    if e[4:] not in COMMANDS:      # one missing entry must not leave the whole toolbox empty
                        continue
                    label, ic, help_text, _m = COMMANDS[e[4:]]
                    self.tools[e] = Tool(e, tr(label), tr(help_text), ic, label)
                    continue
                alg = reg.algorithmById(e)
                if alg is None:
                    continue
                help_text = alg.shortDescription() or alg.shortHelpString() or ""
                label = LABELS.get(e)
                if label:
                    self.tools[e] = Tool(e, tr(label), help_text, icon_name, f"{label} {alg.displayName()} {alg.name()}")
                else:
                    self.tools[e] = Tool(e, alg.displayName(), help_text, icon_name, alg.name())
        self.country_entries, self.country_name = [], ""
        try:  # the tools of the user's country (regions/), shown as their own category
            from . import regions

            # only for a country the user chose: a guess (the computer's settings) is not shown to everyone
            self.country_entries = regions.toolbox_entries(regions.detect.saved() or "")
            self.country_name = regions.region().name
        except Exception:  # noqa: BLE001 - the toolbox works without it
            pass
        for e in self.country_entries:
            alg = None if e in self.tools else reg.algorithmById(e)
            if alg is not None:
                self.tools[e] = Tool(e, alg.displayName(), alg.shortDescription() or alg.shortHelpString() or "",
                                     "world-pin", alg.name())
        n = len(reg.algorithms())
        self.all_btn.setText(tr("All tools ({n}) …").format(n=n))
        self._read_runs()
        self._show_way_back()
        self.populate()

    # ---- the last runs -------------------------------------------------------------------------------------
    def _watch_history(self):
        try:
            from qgis.gui import QgsGui

            registry = QgsGui.historyProviderRegistry()
            registry.entryAdded.connect(self._history_changed)
            registry.entryUpdated.connect(self._history_changed)
            registry.historyCleared.connect(self._history_changed)
        except Exception:  # noqa: BLE001 - without the signals the list is read when the panel is shown
            self._runs_stale = True

    def _history_changed(self, *_):
        if self.isVisible():
            self._runs_timer.start()
        else:
            self._runs_stale = True

    def _read_runs(self):
        try:
            from .tool_window import runs

            self._runs = runs.recent(10)
        except Exception:  # noqa: BLE001 - the toolbox works without the list
            self._runs = []
        self._runs_stale = False

    def refresh_runs(self):
        """Reads the history again and redraws that category only: the user's open categories stay open."""
        self._read_runs()
        for i in range(self.tree.topLevelItemCount()):
            cat = self.tree.topLevelItem(i)
            if cat.data(0, CATEGORY_ROLE) == RUNS:
                cat.takeChildren()
                if self._fill_runs(cat):
                    return
                break
        self.populate()

    def _fill_runs(self, cat):
        words = search_text.fold(self.search.text()).split()
        t = self.plugin.theme.tokens()
        added = 0
        for i, run in enumerate(self._runs):
            title = self._run_title(run)
            hay = search_text.fold(f"{title} {run['alg_id']}")
            if not all(w in hay for w in words):
                continue
            item = QTreeWidgetItem(cat, [title])
            item.setData(0, ROLE, RUN_KEY + str(i))
            item.setToolTip(0, f"{title}\n{tr('Run again with the same settings')}")
            item.setIcon(0, icons.icon("clock-hour-4", t["icon"]))
            added += 1
        return added

    @staticmethod
    def _run_when(run):
        when = run["when"]
        day = QDate(when.year, when.month, when.day)
        days = day.daysTo(QDate.currentDate())
        if days == 0:
            return "\u2066" + when.strftime("%H:%M") + "\u2069"
        return tr("Yesterday") if days == 1 else format_date(day)

    def _run_title(self, run):
        parts = [run["name"]]
        if run["input"]:
            parts.append("\u2068" + run["input"] + "\u2069")
        parts.append(self._run_when(run))
        return " · ".join(parts)

    def _run_of(self, key):
        if key and key.startswith(RUN_KEY):
            i = int(key[len(RUN_KEY):])
            return self._runs[i] if i < len(self._runs) else None
        return None

    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        self._show_way_back()
        if self._runs_stale and self.tools:
            self._runs_timer.start()

    # ---- the way back from the engine's window ----------------------------------------------------------------
    def _show_way_back(self):
        from .tool_window import ENGINE_KEY

        self.ours_btn.setVisible(QgsSettings().value(ENGINE_KEY, False, type=bool))

    def _use_our_window(self):
        from . import tool_window

        tool_window.set_enabled(True)
        self._show_way_back()

    def _favorites(self):
        return [k for k in (QgsSettings().value(FAV_KEY, [], type=list) or []) if k in self.tools]

    def _recent(self):
        return [k for k in (QgsSettings().value(RECENT_KEY, [], type=list) or []) if k in self.tools]

    # ---- view ------------------------------------------------------------
    def populate(self, *_):
        t = self.plugin.theme.tokens()
        words = search_text.fold(self.search.text()).split()
        self.tree.clear()

        def matches(tool):  # hamzas, accents and Persian letters do not matter («اضافة» finds «إضافة»)
            if not words:
                return True
            hay = self._hay.get(tool.key)
            if hay is None:
                hay = self._hay[tool.key] = search_text.fold(f"{tool.name} {tool.english} {tool.key} {tool.help}")
            return all(w in hay for w in words)

        def add_category(title, icon_name, keys, expanded, cat_key=""):
            keys = [k for k in keys if k in self.tools and matches(self.tools[k])]
            if not keys:
                return
            cat = QTreeWidgetItem(self.tree, [title])
            cat.setData(0, CATEGORY_ROLE, cat_key)
            cat.setIcon(0, icons.icon(icon_name, t["accent"]))
            f = cat.font(0)
            f.setBold(True)
            cat.setFont(0, f)
            cat.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for k in keys:
                tool = self.tools[k]
                it = QTreeWidgetItem(cat, [tool.name])
                it.setData(0, ROLE, k)
                it.setToolTip(0, tool.help)
                it.setIcon(0, icons.icon(tool.icon, t["icon"]))
            cat.setExpanded(expanded or bool(words))

        add_category(tr("Favorites"), "star", self._favorites(), True)
        add_category(tr("Recent"), "clock-hour-4", self._recent(), True)
        if self._runs:
            cat = QTreeWidgetItem(self.tree, [tr("Last runs")])
            cat.setData(0, CATEGORY_ROLE, RUNS)
            cat.setIcon(0, icons.icon("clock-hour-4", t["accent"]))
            f = cat.font(0)
            f.setBold(True)
            cat.setFont(0, f)
            cat.setFlags(Qt.ItemFlag.ItemIsEnabled)
            if self._fill_runs(cat):
                cat.setExpanded(True)
            else:
                self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(cat))
        if getattr(self, "country_entries", None):
            add_category(tr("My country: {c}").format(c=self.country_name), "world-pin", self.country_entries, False,
                         "country")
        for key, title, icon_name, entries in CATEGORIES:
            add_category(tr(title), icon_name, entries, False, key)
        self._describe(None)

    def expand_category(self, key):
        """Show one category open and in view (ribbon buttons that point at a part of the toolbox)."""
        if self.search.text():
            self.search.clear()  # repopulates
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.data(0, CATEGORY_ROLE) == key:
                it.setExpanded(True)
                self.tree.scrollToItem(it, QAbstractItemView.ScrollHint.PositionAtTop)
                self.tree.setCurrentItem(it)

    def _describe(self, key):
        run = self._run_of(key)
        self.run_btn.setText(tr("Open with the same settings") if run else tr("Open tool"))
        if run is not None:
            self.run_btn.setEnabled(True)
            self.fav_btn.setVisible(False)
            self.info_label.setText(f"<b>{html.escape(run['name'])}</b><br>"
                                    f"<span>{html.escape(self._run_title(run))}</span><br>"
                                    f"<span>{html.escape(tr('Opens the tool filled in. It does not start it.'))}</span>")
            return
        tool = self.tools.get(key)
        self.run_btn.setEnabled(tool is not None)
        self.fav_btn.setVisible(tool is not None)
        if tool is None:
            self.info_label.setText(f"<span>{html.escape(tr('Choose a tool to see what it does.'))}</span>")
            return
        fav = key in self._favorites()
        self.fav_btn.setText(tr("Remove from favorites") if fav else tr("Add to favorites"))
        help_text = tool.help if "<" in tool.help else html.escape(tool.help)
        self.info_label.setText(f"<b>{html.escape(tool.name)}</b><br><span>{help_text}</span>")

    def _current_key(self):
        item = self.tree.currentItem()
        return item.data(0, ROLE) if item else None

    def _run_first_match(self):
        it = self.tree.topLevelItem(0)
        if it is not None and it.childCount():
            self.run(it.child(0).data(0, ROLE))

    def _context_menu(self, pos):
        item = self.tree.itemAt(pos)
        key = item.data(0, ROLE) if item else None
        if not key or key.startswith(RUN_KEY):
            return
        from .menus.panels import Popup
        from .menus.specs.panels import tool_spec

        menu = Popup(self, tool_spec(key, key in self._favorites()))
        menu.popup(self.tree.viewport().mapToGlobal(pos))

    def _show_qgis_toolbox(self):
        d = self.plugin.runner.dock("ProcessingToolbox")
        if d is not None:
            d.show()
            d.raise_()

    def refresh_theme(self):
        self.widget().setStyleSheet(toolbox_qss(self.plugin.theme.tokens()))
        if self.tools:
            self.populate()

    # ---- actions -------------------------------------------------------
    def toggle_favorite(self, key):
        if not key:
            return
        favs = self._favorites()
        favs = [k for k in favs if k != key] if key in favs else favs + [key]
        QgsSettings().setValue(FAV_KEY, favs)
        self.populate()

    def run(self, key):
        past = self._run_of(key)
        if past is not None:
            from .tool_window import runs

            try:
                runs.rerun(past)
            except Exception as e:  # noqa: BLE001 - a slot: the panel stays
                from qgis.core import Qgis, QgsMessageLog

                QgsMessageLog.logMessage(f"run again: {e!r}", "Biruni GIS", Qgis.MessageLevel.Warning)
            return
        if not key or key not in self.tools:
            return
        recent = [key] + [k for k in self._recent() if k != key]
        QgsSettings().setValue(RECENT_KEY, recent[:8])
        if key.startswith("cmd:"):
            target = COMMANDS[key[4:]][3]
            if hasattr(self.plugin.project, target):
                getattr(self.plugin.project, target)()
            else:  # a command of the Biruni catalogue
                from .commands import CATALOG

                self.plugin.runner.execute(CATALOG[target])
        else:
            self.plugin.runner.open_algorithm(key)
