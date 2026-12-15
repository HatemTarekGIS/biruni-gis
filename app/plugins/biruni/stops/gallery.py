"""The ribbon dropdown of Map Stops: a filter (All / This project / All my projects / a group) and a search box,
the gallery of pictures (click = fly there), then the actions. Refreshed on open."""
from qgis.core import QgsSettings
from qgis.PyQt.QtGui import QAction
from qgis.PyQt.QtCore import QSize, Qt, QTimer
from qgis.PyQt.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QMenu, QToolButton, QVBoxLayout, QWidget,
                                 QWidgetAction)

from .. import icons
from ..i18n import tr
from .model import PROJECT, USER, store_for
from .stoplist import ROLE_STOP, StopListWidget, tile_size

FILTER_KEY = "biruni/stops/filter"
COLUMNS = 3
LIST_W = 548  # three tiles of ~170 px: as wide as the actions below (no empty band)


def _tokens(plugin):
    theme = getattr(plugin, "theme", None)
    if theme is not None:
        return theme.tokens()
    from ..theme import TOKENS

    return TOKENS["light"]


def gallery_qss(t):
    return f"""
#StopsGallery {{ background: {t['menu']}; }}
#StopsGallery QLabel#GalTitle {{ font-weight: 600; font-size: 10.5pt; color: {t['text']}; padding: 0 2px; }}
#StopsGallery QLabel#GalEmpty {{ color: {t['text_dim']}; padding: 18px 10px; }}
#StopsGallery QToolButton#GalFilter {{
    border: 1px solid {t['border']}; border-radius: 6px; padding: 3px 8px; color: {t['text']};
    background: {t['base']};
}}
#StopsGallery QToolButton#GalFilter:hover {{ border-color: {t['accent']}; }}
#StopsGallery QToolButton#GalFilter::menu-indicator {{ image: none; width: 0; }}
#StopsGallery QLineEdit {{
    border: 1px solid {t['border']}; border-radius: 6px; padding: 3px 8px; background: {t['base']};
    color: {t['text']};
}}
#StopsGallery QLineEdit:focus {{ border-color: {t['accent']}; }}
#StopsGallery QListWidget {{ background: transparent; border: none; outline: none; }}
#StopsGallery QFrame#GalRule {{ background: {t['border']}; border: none; }}
"""


def filter_value():
    return QgsSettings().value(FILTER_KEY, "all") or "all"


def filtered(store, value, query=""):
    if value == "project":
        stops = store.stops(PROJECT)
    elif value == "user":
        stops = store.stops(USER)
    elif value.startswith("group:"):
        stops = store.stops(group=value[6:])
    else:
        stops = store.stops()
    if query:
        from .model import search

        stops = search(stops, query)
    return stops


def filter_label(value):
    if value == "project":
        return tr("This project")
    if value == "user":
        return tr("All my projects")
    if value.startswith("group:"):
        return value[6:] or tr("Not in a group")
    return tr("All")


class Gallery(QWidget):
    def __init__(self, plugin, menu=None, parent=None):
        super().__init__(parent)
        self.plugin = plugin
        self.menu = menu
        self.store = store_for(plugin)
        self.value = filter_value()
        self.setObjectName("StopsGallery")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        t = _tokens(plugin)
        self.setStyleSheet(gallery_qss(t))
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 6)
        v.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(6)
        title = QLabel(tr("Saved Views"))
        title.setObjectName("GalTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.filter_btn = QToolButton()
        self.filter_btn.setObjectName("GalFilter")
        self.filter_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.filter_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.filter_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft
                                           if self.layoutDirection() == Qt.LayoutDirection.LeftToRight
                                           else Qt.LayoutDirection.LeftToRight)  # the arrow after the text
        self.filter_btn.setIcon(icons.icon("chevron-down", t["text_dim"]))
        self.filter_btn.setIconSize(QSize(12, 12))
        fm = QMenu(self.filter_btn)
        fm.aboutToShow.connect(self._fill_filter)
        self.filter_btn.setMenu(fm)
        head.addWidget(self.filter_btn)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search saved views"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(170)
        self.search.textChanged.connect(self.refresh)
        self.search.returnPressed.connect(self._enter)
        head.addWidget(self.search)
        v.addLayout(head)
        from .actions import jump_hint

        self.list = StopListWidget(self.tokens, grid=True, editable=False, single_click=True)
        self.list.jump_hint = jump_hint()
        self.list.activated_stop.connect(self._go)
        v.addWidget(self.list)
        self.empty = QLabel()
        self.empty.setObjectName("GalEmpty")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.empty)
        # at least three tiles wide; the menu stretches it to its own width (no empty band beside it)
        self.list.setMinimumWidth(LIST_W)
        self.setMinimumWidth(LIST_W + 20)
        self.refresh()
        QTimer.singleShot(0, self.search.setFocus)

    def tokens(self):
        return _tokens(self.plugin)

    def _fill_filter(self):
        m = self.filter_btn.menu()
        if m.isVisible():
            return
        m.clear()
        options = [("all", tr("All")), ("project", tr("This project")), ("user", tr("All my projects"))]
        for value, text in options:
            a = m.addAction(text)
            a.setCheckable(True)
            a.setChecked(self.value == value)
            a.setData(value)
            a.triggered.connect(self._filtered)
        groups = self.store.groups()
        if groups:
            m.addSeparator()
            for g in groups:
                a = m.addAction(g)
                a.setCheckable(True)
                a.setChecked(self.value == "group:" + g)
                a.setData("group:" + g)
                a.triggered.connect(self._filtered)

    def _filtered(self):
        self.pending_filter = self.sender().data()
        QTimer.singleShot(0, self._apply_filter)

    def _apply_filter(self):
        self.set_filter(self.pending_filter)

    def set_filter(self, value):
        self.value = value
        QgsSettings().setValue(FILTER_KEY, value)
        self.refresh()

    def refresh(self):
        self.filter_btn.setText(filter_label(self.value))
        stops = filtered(self.store, self.value, self.search.text())
        from .actions import numbers

        self.list.populate(stops, show_groups=not self.value.startswith("group:"), numbers=numbers(self.store),
                           keep_selection=False)
        has = bool(stops)
        self.list.setVisible(has)
        self.empty.setVisible(not has)
        if not has:
            if self.search.text():
                self.empty.setText(tr("No saved view matches «{q}».").format(q=self.search.text()))
            else:
                self.empty.setText(tr("No saved views yet. «Save this view» saves what the map shows now - the place, the scale and a picture."))
        # the height: whole rows, at most about two and a half (more scroll)
        n_tiles = len(stops)
        headers = len({s.group for s in stops}) if any(s.group for s in stops) and \
            not self.value.startswith("group:") else 0
        rows = sum(-(-len([s for s in stops if s.group == g]) // COLUMNS)
                   for g in {s.group for s in stops}) if headers else -(-n_tiles // COLUMNS)
        th = tile_size(LIST_W - 14, self.list.spacing()).height() + 2 * self.list.spacing()
        want = rows * th + headers * 34 + 8
        self.list.setFixedHeight(max(th + 10, min(want, int(2.55 * th) + 10)))
        self.adjustSize()

    def _enter(self):
        """Enter in the search box: go to the first stop found."""
        items = [i for i in self.list.stop_items() if not i.isHidden()]
        if items:
            self._go(items[0].data(ROLE_STOP).id)

    def _go(self, sid):
        if self.menu is not None:
            self.menu.close()
        self.pending_stop = sid
        QTimer.singleShot(0, self._go_pending)

    def _go_pending(self):
        from .actions import go_to

        go_to(self.plugin, self.pending_stop)

    def refresh_actions(self):
        from . import view_history
        from ..menus.keys import mnemonic, shortcut

        history = view_history(self.plugin)
        has_stops = bool(self.store.stops())
        enabled = {"go_back": history.can_go(-1), "go_forward": history.can_go(1),
                   "play_tour": has_stops, "export_stops": has_stops}
        used = set()
        for action in self.rows:
            row = action.menu_row
            native = self.plugin.iface.mainWindow().findChild(QAction, row.native) if row.native else None
            active = enabled.get(row.key, True)
            label = mnemonic(row.text, used)
            if not active:
                reason = tr("No saved views") if row.key in ("play_tour", "export_stops") else tr("No view history")
                label += "  ·  " + reason
            action.setText(label + shortcut(native))
            action.setEnabled(active)


def fill_menu(plugin, menu):
    from ..menus.host import host_for
    from ..menus.spec import Row

    if menu.isVisible():
        return
    t = _tokens(plugin)
    gal = Gallery(plugin, menu)
    wa = QWidgetAction(menu)
    wa.setDefaultWidget(gal)
    menu.addAction(wa)
    gal.rows = []
    host = host_for(plugin)
    for op, icon, label, native in (
            ("new_stop", "map-pin-plus", "Save this view", "BiruniNewStop"),
            ("go_back", "arrow-back", "Back to the previous view", "BiruniViewBack"),
            ("go_forward", "arrow-forward", "Forward to the next view", "BiruniViewForward"),
            ("open_manager", "list-details", "Manage saved views…", ""),
            ("play_tour", "stops/player-play", "Play as a tour", ""),
            ("send_to_phone", "device-mobile-pin", "Send this view to a phone…", ""),
            ("export_stops", "file-export", "Export…", ""),
            ("import_stops", "file-import", "Import…", ""),
            ("options", "settings", "Options…", "")):
        if op in ("new_stop", "open_manager", "export_stops"):
            menu.addSeparator()
        action = menu.addAction(icons.icon(icon, t["icon"], t["icon_disabled"]), tr(label))
        action.setData(("map_stops", op))
        action.menu_row = Row(op, tr(label), run="stop", args=(op,), native=native)
        action.triggered.connect(host._on_triggered)
        gal.rows.append(action)
    gal.refresh_actions()
    return gal
