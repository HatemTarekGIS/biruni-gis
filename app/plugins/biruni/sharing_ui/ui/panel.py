"""The panel "Share" (lane A). Object name "BiruniSharing"; pages home, door, plan, receipt, shared.

A page is built when it is shown and thrown away when another is: nothing on it can be stale. Opening any page starts
nothing and asks the network nothing."""
import logging

from qgis.PyQt.QtCore import QEvent, Qt, QTimer
from qgis.PyQt.QtGui import QFontMetrics, QKeySequence, QShortcut
from qgis.PyQt.QtWidgets import QHBoxLayout, QWidget

from ...i18n import tr
from ...ui_kit.dock import KitDock, open_beside
from ...ui_kit.safe import alive
from ...ui_kit.qss import kit_qss
from ...ui_kit import tokens as tk
from ...widgets import rtl_labels
from .. import registry, ribbon_mode, run_command, set_ribbon_mode, words
from ..model import DOORS
from .door_page import ICONS, DoorPage, Label, LineRow, Page, focus_chain, is_rtl, link
from .plan_card import PlanCard
from .receipt_card import ReceiptCard
from .shared_now import LIVE, ItemList, Lister, SharedNow

_log = logging.getLogger("biruni.sharing")
NAME = "BiruniSharing"
POLL_MS = 5000
HOME_ROWS = 3
_DOCK = {}                        # id(plugin) -> the dock
_DOOR_SOURCES = {"field": ("phones",), "team": ("rooms",), "client": ("live", "dashboards", "pubmaps")}


def _extra_qss(t, root):
    r = f"#{root}"
    return f"""
{r} QLabel#Heading {{ font-size: 11pt; font-weight: 700; color: {t['text']}; }}
{r} QLabel#Good {{ color: {t['success']}; }}
{r} QLabel#Caption {{ color: {t['caption']}; }}
{r} QPushButton#Link {{ background: transparent; border: 2px solid transparent; border-radius: 4px; padding: 1px 2px;
    color: {t['accent']}; }}
{r} QPushButton#Link:hover {{ text-decoration: underline; }}
{r} QPushButton#Link:focus {{ border-color: {t['accent']}; }}
{r} QPushButton#Link:disabled {{ color: {t['text_disabled']}; }}
"""


class HomePage(Page):
    """Three doors, the first things that are shared now, and the way back to the old buttons."""

    back = False

    def __init__(self, dock, lister, parent=None):
        super().__init__(dock, parent)
        self.lister = lister
        self.rows = []
        hints = []
        for door in DOORS:
            title, hint = words.door(door)
            hints.append(hint)
            self.rows.append(self.row(door, title, ICONS[door], hint, slot=self._door))
        self.hint = self.add(Label(hints[0], "Hint"))
        self.hint.setMinimumHeight(2 * QFontMetrics(self.hint.font()).height() + 2)
        for r in self.rows:
            r.looked.connect(self.hint.set_text)
        line = QHBoxLayout()
        line.setContentsMargins(0, 4, 0, 0)
        self.count = Label("", "Section")
        line.addWidget(self.count, 1)
        self.show_all = link(tr("Show all"), "", "all")
        self.show_all.picked.connect(self._all)
        line.addWidget(self.show_all, 0, Qt.AlignmentFlag.AlignVCenter)
        self.col.addLayout(line)
        self.empty = self.add(Label("", "Hint"))
        self.items = self.add(ItemList(lister, compact=True, limit=HOME_ROWS))
        self.items.act.connect(dock.item_act)
        self.col.addSpacing(8)
        self.old = self.add(LineRow("ribbon", "", flat=True))
        self.old.picked.connect(self._ribbon)
        self.said = self.add(Label("", "Hint"))
        self.said.hide()
        self._label_ribbon()
        self.items_changed()

    def header(self):
        return tr("Share"), tr("Who do you want to share with?")

    def _door(self, door):
        self.go.emit("door", door)

    def _all(self, _key, _action):
        self.go.emit("shared", "")

    def _label_ribbon(self):
        doors = ribbon_mode() == "doors"
        text = tr("Show the old buttons again") if doors else tr("Show the three doors on the ribbon")
        self.old.set_title(text)

    def _ribbon(self, _key):
        set_ribbon_mode("classic" if ribbon_mode() == "doors" else "doors")
        self._label_ribbon()
        rebuild = getattr(self.plugin, "rebuild_sharing_ribbon", None)        # WP-I adds it
        if rebuild is not None:
            rebuild()
        else:
            self.said.set_text(tr("The change shows when Biruni is next started."))
            self.said.show()

    def items_changed(self):
        self.items.refresh_rows()
        n = len([i for i in self.lister.items if i.kind != "unreadable"])
        self.count.set_text(tr("What is shared now ({n})").format(n=n) if n else tr("What is shared now"))
        self.show_all.setVisible(len(self.lister.items) > 0)
        if not self.lister.loaded:
            self.empty.set_text(tr("Looking\u2026"))
        else:
            self.empty.set_text("" if self.lister.items else tr("Nothing of yours is shared or open now."))
        self.empty.setVisible(bool(self.empty.accessibleName()))
        self.items.setVisible(self.items.count() > 0)


class SharingDock(KitDock):
    """A ui_kit.KitDock: the header, the Back link, one page, and the page's own footer."""

    def __init__(self, plugin, parent=None):
        self.page = None
        self._history = []                 # [(name, argument)], the page shown is the last
        self.advanced = {}                 # door -> "Advanced" left open
        self._receipt = None
        self._ready = False
        super().__init__(plugin, NAME, tr("Share"), "share", "", parent)
        self._ready = True
        self.lister = Lister(plugin, self)
        self._conns.connect(self.lister.changed, self._items_changed)
        self.back_line = QWidget()
        line = QHBoxLayout(self.back_line)
        line.setContentsMargins(0, 0, 0, 0)
        arrow = "\u2192 " if is_rtl() else "\u2190 "
        self.back_button = link(arrow + tr("Back"), "", "back")
        self.back_button.setAccessibleName(tr("Back"))
        self.back_button.picked.connect(self._back)
        line.addWidget(self.back_button)
        line.addStretch(1)
        self.add(self.back_line)
        self.holder = QWidget()
        self.holder_line = QHBoxLayout(self.holder)
        self.holder_line.setContentsMargins(0, 0, 0, 0)
        self.add(self.holder)
        self.body.addStretch(1)
        self.escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self.escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.escape.activated.connect(self.go_back)
        self.poll = QTimer(self)
        self.poll.setInterval(POLL_MS)
        self.poll.timeout.connect(self._poll)
        self.visibilityChanged.connect(self._visible)

    def refresh_theme(self):
        if self._closed or not alive(self.root):
            return
        t = tk.tokens(self.plugin)
        root = NAME + "Root"
        qss = kit_qss(t, root) + _extra_qss(t, root)
        if self.root.styleSheet() != qss:
            self.root.setStyleSheet(qss)
        self.header.recolor(t)

    def shutdown(self):
        if not self._closed:
            self.poll.stop()
            self.lister.stop_timer()
            self._drop_page()
            docks = getattr(self.plugin, "docks", None)
            if isinstance(docks, list) and self in docks:
                docks.remove(self)
            if _DOCK.get(id(self.plugin)) is self:
                del _DOCK[id(self.plugin)]
        super().shutdown()

    def closeEvent(self, event):   # noqa: N802
        self.poll.stop()
        super().closeEvent(event)

    def changeEvent(self, event):   # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.LayoutDirectionChange and self._ready and self._history:
            self.later.call("rebuild")

    # -- pages ------------------------------------------------------------------------------------------------------
    def current(self):
        return self._history[-1] if self._history else ("", "")

    def navigate(self, name, arg="", push=True):
        """Show a page: home, door (arg: the door), plan (arg: the purpose), shared. Unknown ones give the home."""
        if name == "door" and arg not in DOORS:
            name, arg = "home", ""
        if name == "plan":
            try:
                registry.purpose(arg)
            except KeyError:
                name, arg = "home", ""
        if name not in ("home", "door", "plan", "shared", "receipt"):
            name, arg = "home", ""
        if name == "home":
            self._history = []
        elif not self._history:
            self._history = [("home", "")]
        if not push and self._history:
            self._history.pop()
        if not self._history or self._history[-1] != (name, arg):
            self._history.append((name, arg))
        self.lister.notices.clear()
        self._show()

    def go_back(self):
        if len(self._history) > 1:
            self._history.pop()
            self.lister.notices.clear()
            self._show()

    def _back(self, _key, _action):
        self.go_back()

    def show_receipt(self, plan, outcome, started):
        """After a way worked: the receipt takes the plan's place, Back leads to the door."""
        self._receipt = (plan, outcome, started)
        self.lister.refresh(True)
        self.navigate("receipt", plan.way, push=False)

    def _make(self, name, arg):
        if name == "door":
            keep = _DoorItems(arg)
            return DoorPage(self, arg, ItemList(self.lister, keep, compact=True, notices=True),
                            self.advanced.get(arg, False))
        if name == "plan":
            return PlanCard(self, arg)
        if name == "receipt" and self._receipt is not None:
            return ReceiptCard(self, *self._receipt)
        if name == "shared":
            return SharedNow(self, self.lister)
        return HomePage(self, self.lister)

    def _drop_page(self):
        page, self.page = self.page, None
        if page is None or not alive(page):
            return
        if hasattr(page, "teardown"):
            page.teardown()
        footer = page.footer
        if footer is not None:
            self.footer.removeWidget(footer)
            footer.hide()
            footer.deleteLater()
        self.holder_line.removeWidget(page)
        page.hide()
        page.setParent(None)
        page.deleteLater()

    def _show(self):
        name, arg = self.current()
        self._drop_page()
        page = self._make(name, arg)
        self.page = page
        page.go.connect(self._go)
        if isinstance(page, DoorPage):
            page.command.connect(self._command)
            page.items.act.connect(self.item_act)
        self.holder_line.addWidget(page)
        if page.footer is not None:
            self.footer.addWidget(page.footer)
        self.footer_frame.setVisible(page.footer is not None)
        self.back_line.setVisible(page.back)
        self.set_header(title=page.header()[0], subtitle=page.header()[1])
        rtl_labels(self.root)
        self.order_focus(top=True)
        if name != "plan":
            self.lister.refresh(True)

    def rebuild(self):
        if self._history:
            self._show()

    def refresh_page(self):
        if isinstance(self.page, PlanCard):
            self.page.refresh()

    def run_way(self):
        if isinstance(self.page, PlanCard):
            self.page.run()

    def order_focus(self, top=False):
        """Tab goes down the page as it is read."""
        if self.page is None:
            return
        chain = []
        if self.back_line.isVisibleTo(self.root):
            chain.append(self.back_button)
        chain += focus_chain(self.page)
        if self.page.footer is not None:
            chain += focus_chain(self.page.footer)
        for first, second in zip(chain, chain[1:]):
            QWidget.setTabOrder(first, second)
        if top:
            self.scroll_to_top()

    def _go(self, name, arg):
        self.navigate(name, arg)

    def _command(self, cid):
        try:
            run_command(self.plugin, cid)
        except Exception:  # noqa: BLE001
            _log.exception("sharing: %s could not be run", cid)

    # -- what is shared ---------------------------------------------------------------------------------------------
    def item_act(self, key, action):
        if action == "__show__":
            self.lister.show(key)
            return
        self.later.call("press_item", key, action)

    def press_item(self, key, action):
        self.lister.stop(key, action, parent=self)

    def _items_changed(self):
        if self.page is not None and alive(self.page):
            self.page.items_changed()
            rtl_labels(self.page)
            self.order_focus()

    def _poll(self):
        if isinstance(self.page, ReceiptCard):
            self.page.tick()
        if self.current()[0] in ("home", "door", "receipt", "shared"):
            self.lister.refresh(False)

    def _visible(self, on):
        if on and not self._closed:
            self.poll.start()
            if self.current()[0] in ("home", "door", "receipt", "shared"):
                self.lister.refresh(False)
        else:
            self.poll.stop()


class _DoorItems:
    """Keeps the running things of one door."""

    def __init__(self, door):
        self.sources = _DOOR_SOURCES[door]

    def __call__(self, item):
        return item.source in self.sources and item.reach in LIVE

    def __eq__(self, other):
        return isinstance(other, _DoorItems) and other.sources == self.sources


def open_dock(plugin, door="", purpose=""):
    """Open the panel: home, a door's page, a purpose's plan card, or with door "shared" the list. -> the dock."""
    dock = _DOCK.get(id(plugin))
    if dock is None or not alive(dock) or dock._closed:
        dock = SharingDock(plugin)
        _DOCK[id(plugin)] = dock
        docks = getattr(plugin, "docks", None)
        if isinstance(docks, list):
            docks.append(dock)
    open_beside(plugin, dock)
    if door == "shared":
        dock.navigate("home")
        dock.navigate("shared")
    elif purpose:
        try:
            door = door or registry.purpose(purpose).door
        except KeyError:
            purpose = ""
        dock.navigate("home")
        if door in DOORS:
            dock.navigate("door", door)
        if purpose:
            dock.navigate("plan", purpose)
    else:
        dock.navigate("home")
        if door:
            dock.navigate("door", door)
    return dock


def close_dock(plugin):
    dock = _DOCK.pop(id(plugin), None)
    if dock is not None and alive(dock):
        dock.shutdown()
