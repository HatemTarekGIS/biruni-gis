"""Small widget kit for the capture jobs and templates screens: chips, meters, cards, flow grid, empty state,
stepper, overflow menu button and search box.

Colours come from the plugin theme (`tokens(widget)` walks the parents for `plugin.theme`, then falls back to the
application palette and `theme.TOKENS`), icons are Tabler SVGs from `icons.icon`, nothing here draws an emoji, and
every widget follows the layout direction (the fill of a meter, the order of a stepper and the flow of a grid
mirror in right-to-left languages)."""
import re

from qgis.PyQt.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPainterPath
from qgis.PyQt.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLayout, QLineEdit, QMenu, QPushButton,
                                 QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .. import icons
from ..i18n import is_rtl, tr
from ..theme import TOKENS
from ..widgets import panel_qss

# status colours the plugin theme has no tokens for: (foreground, soft background) per mode
_STATUS = {
    "light": {"ok": "#17784B", "ok_soft": "#DCF3E7", "warn": "#9A5B00", "warn_soft": "#FCEBCF",
              "err": "#B42318", "err_soft": "#FDE4E4"},
    "dark": {"ok": "#4BDB97", "ok_soft": "#17352A", "warn": "#F5B34A", "warn_soft": "#3B2D12",
             "err": "#FF8A80", "err_soft": "#3D1D1F"},
}
CHIP_KINDS = ("neutral", "accent", "ok", "warn", "err")
_PICTO_RE = re.compile("[←-⇿⌀-⏿■-➿⤀-⥿⬀-⯿️‍"
                       "\U0001f000-\U0001faff]")
# arrows and the plain geometric bullets are ordinary typography; the rest of those blocks are pictographs
_PICTO_OK = set("←↑→↓↔↕↩↪●○■□▪▫▲▼◀▶")


def find_pictographs(text):
    """The emoji / pictograph characters in `text` (a list; empty when the text is clean)."""
    return [c for c in _PICTO_RE.findall(str(text or "")) if c not in _PICTO_OK]


def lri(text):
    """Wrap a Latin / ID run (a template id, a version, a number) so it does not reorder inside RTL text."""
    return f"⁦{text}⁩" if is_rtl() else str(text)


# ---- theme --------------------------------------------------------------------------------------------------------

def _theme_of(widget):
    w = widget
    seen = 0
    while w is not None and seen < 64:
        for holder in (getattr(w, "plugin", None), w):
            th = getattr(holder, "theme", None) if holder is not None else None
            if th is not None and callable(getattr(th, "tokens", None)):
                return th
        w = w.parentWidget() if hasattr(w, "parentWidget") else None
        seen += 1
    return None


def tokens(widget=None):
    """Theme tokens for `widget` plus the status colours (ok/warn/err and their soft backgrounds) and `dark`."""
    th = _theme_of(widget)
    if th is not None:
        base = th.tokens()
        dark = bool(th.is_dark()) if callable(getattr(th, "is_dark", None)) else base.get("window") == TOKENS["dark"]["window"]
    else:
        app = QApplication.instance()
        dark = bool(app is not None and app.palette().window().color().lightness() < 128)
        base = TOKENS["dark" if dark else "light"]
    out = dict(base)
    out.update(_STATUS["dark" if dark else "light"])
    out["dark"] = dark
    return out


def qss(t=None, root=None):
    """Stylesheet for a capture page: the shared panel names (Card, Hint, Title, Primary, Flat ...) and the kit's.

    With `root` the rules are scoped to `#root`; without it they apply to the widget the sheet is set on."""
    t = t or tokens(None)
    r = f"#{root} " if root else ""
    base = panel_qss(t, root) if root else panel_qss(t, "__r__").replace("#__r__ ", "")
    return base + f"""
{r}QFrame#CapCard {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 10px; }}
{r}QFrame#CapCard:hover {{ background: {t['card_hover']}; border-color: {t['mid']}; }}
{r}QFrame#CapCard[selected="true"] {{ border: 2px solid {t['accent']}; }}
{r}QFrame#CapCard:focus {{ border: 2px solid {t['accent']}; }}
{r}QPushButton#Link {{ border: none; background: transparent; color: {t['accent']}; padding: 6px 8px; }}
{r}QPushButton#Link:hover {{ text-decoration: underline; }}
{r}QLineEdit#CapSearch {{ background: {t['base']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 6px 8px; }}
{r}QLineEdit#CapSearch:focus {{ border-color: {t['accent']}; }}
{r}QToolButton#Flat::menu-indicator {{ image: none; width: 0px; }}
"""


def _icon(name, color, fallback="info-circle"):
    return icons.icon(name if icons.exists(name) else fallback, color)


def _repolish(w):
    st = w.style()
    st.unpolish(w)
    st.polish(w)
    w.update()


class _Themed:
    """Mixin: remembers the tokens it was styled with and re-styles when they change (a theme switch)."""
    _applied = None

    def _theme_tick(self):
        t = tokens(self)
        if t != self._applied:
            self._applied = t
            self.refresh_theme()

    def refresh_theme(self):  # pragma: no cover - overridden
        pass


# ---- Chip ---------------------------------------------------------------------------------------------------------

class Chip(_Themed, QFrame):
    """A small rounded status label: optional Tabler icon, text, and a kind (neutral, accent, ok, warn, err)."""

    def __init__(self, text="", kind="neutral", icon=None, parent=None):
        super().__init__(parent)
        self.setObjectName("CapChip")
        self._kind = kind if kind in CHIP_KINDS else "neutral"
        self._icon = icon
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 2, 8, 2)
        lay.setSpacing(4)
        self._ic = QLabel()
        self._ic.setFixedSize(14, 14)
        self._lab = QLabel(text)
        lay.addWidget(self._ic)
        lay.addWidget(self._lab)
        self._ic.setVisible(bool(icon))
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._theme_tick()

    def text(self):
        return self._lab.text()

    def setText(self, text):
        self._lab.setText(text)

    def kind(self):
        return self._kind

    def setKind(self, kind):
        kind = kind if kind in CHIP_KINDS else "neutral"
        if kind != self._kind:
            self._kind = kind
            self.refresh_theme()

    def setIcon(self, name):
        self._icon = name
        self._ic.setVisible(bool(name))
        self.refresh_theme()

    def _colors(self, t):
        return {"neutral": (t["hover"], t["text_dim"]), "accent": (t["accent_soft"], t["accent"]),
                "ok": (t["ok_soft"], t["ok"]), "warn": (t["warn_soft"], t["warn"]),
                "err": (t["err_soft"], t["err"])}[self._kind]

    def refresh_theme(self):
        t = self._applied or tokens(self)
        bg, fg = self._colors(t)
        self.setStyleSheet(f"QFrame#CapChip {{ background: {bg}; border-radius: 10px; }}"
                           f"QFrame#CapChip QLabel {{ color: {fg}; background: transparent; font-weight: 600; }}")
        if self._icon:
            self._ic.setPixmap(_icon(self._icon, fg).pixmap(14, 14))

    def showEvent(self, e):  # noqa: N802
        self._theme_tick()
        super().showEvent(e)


# ---- MeterBar -----------------------------------------------------------------------------------------------------

class MeterBar(QWidget):
    """A thin progress / size meter. Fills from the right in RTL. Turns amber past 80 % and red past 100 %
    unless a fixed kind is set."""

    def __init__(self, value=0, maximum=100, parent=None):
        super().__init__(parent)
        self._value, self._max, self._kind = float(value), float(maximum) or 1.0, None
        self.setFixedHeight(8)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def value(self):
        return self._value

    def maximum(self):
        return self._max

    def setMaximum(self, m):
        self._max = float(m) or 1.0
        self.update()

    def setValue(self, v):
        self._value = max(0.0, float(v))
        self.update()

    def fraction(self):
        return max(0.0, min(1.0, self._value / self._max))

    def setKind(self, kind):
        self._kind = kind if kind in CHIP_KINDS else None
        self.update()

    def kind(self):
        if self._kind:
            return self._kind
        f = self._value / self._max
        return "err" if f > 1.0 else "warn" if f > 0.8 else "accent"

    def fill_color(self):
        t = tokens(self)
        return QColor({"neutral": t["text_dim"], "accent": t["accent"], "ok": t["ok"], "warn": t["warn"],
                       "err": t["err"]}[self.kind()])

    def paintEvent(self, e):  # noqa: N802
        t = tokens(self)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self.rect().adjusted(0, 0, -1, -1)
        radius = r.height() / 2
        track = QPainterPath()
        track.addRoundedRect(r.x(), r.y(), r.width(), r.height(), radius, radius)
        p.fillPath(track, QColor(t["mid"] if t["dark"] else t["border"]))
        w = round(r.width() * self.fraction())
        if w > 0:
            w = max(w, r.height())
            x = r.right() + 1 - w if self.layoutDirection() == Qt.LayoutDirection.RightToLeft else r.x()
            fill = QPainterPath()
            fill.addRoundedRect(x, r.y(), w, r.height(), radius, radius)
            p.fillPath(fill, self.fill_color())
        p.end()


# ---- IconBadge ----------------------------------------------------------------------------------------------------

class IconBadge(_Themed, QLabel):
    """A rounded square with a Tabler icon in the accent colour (template and empty-state pictures)."""

    def __init__(self, name, size=40, kind="accent", parent=None):
        super().__init__(parent)
        self._name, self._size, self._kind = name, int(size), kind if kind in CHIP_KINDS else "accent"
        self.setObjectName("CapBadge")
        self.setFixedSize(self._size, self._size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._theme_tick()

    def name(self):
        return self._name

    def setName(self, name):
        self._name = name
        self.refresh_theme()

    def refresh_theme(self):
        t = self._applied or tokens(self)
        bg, fg = {"neutral": (t["hover"], t["text_dim"]), "accent": (t["accent_soft"], t["accent"]),
                  "ok": (t["ok_soft"], t["ok"]), "warn": (t["warn_soft"], t["warn"]),
                  "err": (t["err_soft"], t["err"])}[self._kind]
        self.setStyleSheet(f"QLabel#CapBadge {{ background: {bg}; border-radius: {max(6, self._size // 4)}px; }}")
        inner = max(14, round(self._size * 0.55))
        self.setPixmap(_icon(self._name, fg).pixmap(inner, inner))

    def showEvent(self, e):  # noqa: N802
        self._theme_tick()
        super().showEvent(e)


# ---- CardFrame ----------------------------------------------------------------------------------------------------

class CardFrame(_Themed, QFrame):
    """A clickable, focusable card. Enter, Return or Space activates it, the Menu key (or a right click) asks for
    its overflow menu, a double click activates. Put the content in `self.body` (a QVBoxLayout)."""

    clicked = pyqtSignal()
    activated = pyqtSignal()
    menuRequested = pyqtSignal(QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("CapCard")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("selected", False)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(14, 12, 14, 12)
        self.body.setSpacing(6)
        self._theme_tick()

    def isSelected(self):
        return bool(self.property("selected"))

    def setSelected(self, on):
        if bool(on) != self.isSelected():
            self.setProperty("selected", bool(on))
            _repolish(self)

    def refresh_theme(self):
        self.setStyleSheet(_card_qss(self._applied or tokens(self)))

    def showEvent(self, e):  # noqa: N802
        self._theme_tick()
        super().showEvent(e)

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            self.clicked.emit()
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.activated.emit()
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e):  # noqa: N802
        self.clicked.emit()
        self.menuRequested.emit(e.globalPos())

    def keyPressEvent(self, e):  # noqa: N802
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            self.activated.emit()
            e.accept()
        elif e.key() == Qt.Key.Key_Menu:
            self.menuRequested.emit(self.mapToGlobal(self.rect().center()))
            e.accept()
        else:
            super().keyPressEvent(e)


def _card_qss(t):
    return (f"QFrame#CapCard {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 10px; }}"
            f"QFrame#CapCard:hover {{ background: {t['card_hover']}; border-color: {t['mid']}; }}"
            f"QFrame#CapCard[selected=\"true\"] {{ border: 2px solid {t['accent']}; }}"
            f"QFrame#CapCard:focus {{ border: 2px solid {t['accent']}; }}"
            "QFrame#CapCard QLabel { background: transparent; }")


# ---- FlowGrid -----------------------------------------------------------------------------------------------------

class _FlowLayout(QLayout):
    """Wraps its items into rows. Rows start at the right in RTL. A fixed cell size gives an even grid."""

    def __init__(self, parent=None, spacing=12):
        super().__init__(parent)
        self._items = []
        self._cell = None
        self._cols = 1
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):  # noqa: N802
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def setCell(self, size):  # noqa: N802
        self._cell = size
        self.invalidate()

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self):  # noqa: N802
        return True

    def heightForWidth(self, w):  # noqa: N802
        return self._flow(QRect(0, 0, w, 0), False)

    def setGeometry(self, rect):  # noqa: N802
        super().setGeometry(rect)
        self._flow(rect, True)

    def sizeHint(self):  # noqa: N802
        return self.minimumSize()

    def minimumSize(self):  # noqa: N802
        m = self.contentsMargins()
        size = QSize(0, 0)
        for it in self._items:
            size = size.expandedTo(self._cell or it.minimumSize())
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _flow(self, rect, apply):
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        rtl = self.parentWidget() is not None and self.parentWidget().layoutDirection() == Qt.LayoutDirection.RightToLeft
        sp = self.spacing()
        x = y = line_h = used = cols = 0
        best = 0
        for it in self._items:
            if it.isEmpty():
                continue
            sz = self._cell or it.sizeHint()
            if used > 0 and used + sz.width() > eff.width():
                y += line_h + sp
                used = line_h = 0
                best = max(best, cols)
                cols = 0
            if apply:
                left = eff.right() + 1 - used - sz.width() if rtl else eff.x() + used
                it.setGeometry(QRect(QPoint(left, eff.y() + y), sz))
            used += sz.width() + sp
            cols += 1
            line_h = max(line_h, sz.height())
        self._cols = max(best, cols, 1)
        return y + line_h + m.top() + m.bottom()

    def columns(self):
        return self._cols


class FlowGrid(QWidget):
    """Cards that reflow with the width (wrapping rows), mirrored in RTL. Use inside a scroll area."""

    def __init__(self, cell=None, spacing=12, parent=None):
        super().__init__(parent)
        self._flow = _FlowLayout(self, spacing)
        if cell is not None:
            self._flow.setCell(QSize(*cell) if not isinstance(cell, QSize) else cell)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

    def setCellSize(self, w, h):  # noqa: N802
        self._flow.setCell(QSize(w, h))

    def addCard(self, widget):  # noqa: N802
        self._flow.addWidget(widget)
        widget.show()
        self._flow.invalidate()

    def cards(self):
        return [self._flow.itemAt(i).widget() for i in range(self._flow.count())]

    def clear(self):
        while self._flow.count():
            it = self._flow.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        self._flow.invalidate()

    def columns(self):
        return self._flow.columns()

    def hasHeightForWidth(self):  # noqa: N802
        return True

    def heightForWidth(self, w):  # noqa: N802
        return self._flow.heightForWidth(w)

    def sizeHint(self):  # noqa: N802
        return QSize(self._flow.minimumSize().width(), self._flow.heightForWidth(max(self.width(), 1)))

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self.setMinimumHeight(self._flow.heightForWidth(self.width()))


# ---- EmptyState ---------------------------------------------------------------------------------------------------

class EmptyState(_Themed, QWidget):
    """A centred call to action: icon badge, title, explanation, a primary button and an optional link button."""

    primaryClicked = pyqtSignal()
    secondaryClicked = pyqtSignal()

    def __init__(self, icon, title, text="", primary=None, secondary=None, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(10)
        self.badge = IconBadge(icon, 64)
        lay.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignHCenter)
        self.title = QLabel(title)
        self.title.setObjectName("Title")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.title)
        self.text = QLabel(text)
        self.text.setObjectName("Hint")
        self.text.setWordWrap(True)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setVisible(bool(text))
        lay.addWidget(self.text)
        row = QHBoxLayout()
        row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.primary = QPushButton(primary or "")
        self.primary.setObjectName("Primary")
        self.primary.setVisible(bool(primary))
        self.primary.clicked.connect(self.primaryClicked)
        self.secondary = QPushButton(secondary or "")
        self.secondary.setObjectName("Link")
        self.secondary.setVisible(bool(secondary))
        self.secondary.clicked.connect(self.secondaryClicked)
        row.addWidget(self.primary)
        row.addWidget(self.secondary)
        lay.addLayout(row)
        self._theme_tick()

    def refresh_theme(self):
        self.setStyleSheet(qss(self._applied or tokens(self)))

    def showEvent(self, e):  # noqa: N802
        self._theme_tick()
        super().showEvent(e)


# ---- Stepper ------------------------------------------------------------------------------------------------------

class Stepper(_Themed, QWidget):
    """The numbered steps of a wizard: done steps show a check, the current one is filled, the rest are outlined.
    Laid out with the layout direction, so it runs right to left in Arabic. Done steps can be clicked to go back."""

    stepRequested = pyqtSignal(int)

    def __init__(self, steps, parent=None):
        super().__init__(parent)
        self._steps = list(steps)
        self._current = 0
        self._dots, self._labels, self._bars = [], [], []
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        for i, text in enumerate(self._steps):
            if i:
                bar = QFrame()
                bar.setFixedHeight(2)
                bar.setMinimumWidth(24)
                bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                self._bars.append(bar)
                lay.addWidget(bar, 1)
            dot = QToolButton()
            dot.setFixedSize(26, 26)
            dot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            dot.clicked.connect(lambda _=False, k=i: self._clicked(k))
            lab = QLabel(text)
            self._dots.append(dot)
            self._labels.append(lab)
            lay.addWidget(dot)
            lay.addWidget(lab)
        self._theme_tick()

    def count(self):
        return len(self._steps)

    def current(self):
        return self._current

    def setCurrent(self, i):  # noqa: N802
        self._current = max(0, min(len(self._steps) - 1, int(i)))
        self.refresh_theme()

    def state(self, i):
        return "done" if i < self._current else "current" if i == self._current else "todo"

    def _clicked(self, k):
        if k < self._current:
            self.stepRequested.emit(k)

    def refresh_theme(self):
        t = self._applied or tokens(self)
        for i, (dot, lab) in enumerate(zip(self._dots, self._labels)):
            st = self.state(i)
            if st == "todo":
                dot.setStyleSheet(f"QToolButton {{ border: 2px solid {t['mid']}; border-radius: 13px; "
                                  f"color: {t['text_dim']}; background: transparent; font-weight: 600; }}")
            else:
                dot.setStyleSheet(f"QToolButton {{ border: 2px solid {t['accent']}; border-radius: 13px; "
                                  f"color: {t['accent_text']}; background: {t['accent']}; font-weight: 600; }}")
            if st == "done":
                dot.setText("")
                dot.setIcon(_icon("check", t["accent_text"]))
                dot.setCursor(Qt.CursorShape.PointingHandCursor)
            else:
                dot.setIcon(QIcon())
                dot.setText(str(i + 1))
                dot.setCursor(Qt.CursorShape.ArrowCursor)
            lab.setStyleSheet(f"color: {t['text'] if st != 'todo' else t['text_dim']}; "
                              f"font-weight: {'700' if st == 'current' else '500'};")
        for i, bar in enumerate(self._bars):
            bar.setStyleSheet(f"background: {t['accent'] if i < self._current else t['border']}; border: none;")

    def showEvent(self, e):  # noqa: N802
        self._theme_tick()
        super().showEvent(e)


# ---- MoreButton ---------------------------------------------------------------------------------------------------

class MoreButton(QToolButton):
    """The overflow (three dots) button with a menu: `add(text, callback, icon=None, danger=False)`."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Flat")
        self.setAutoRaise(True)
        self.setToolTip(tr("More actions"))
        self.setAccessibleName(tr("More actions"))
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setStyleSheet("QToolButton::menu-indicator { image: none; width: 0px; }")  # the dots are the whole look: no arrow
        self._menu = QMenu(self)
        self._menu.aboutToShow.connect(self._prepare_menu)
        self._menu.aboutToHide.connect(self._menu_hidden)
        self._interacting = False
        self._pending = []
        self._clear_pending = False
        self.setMenu(self._menu)
        self.setFixedSize(30, 28)
        self._set_icon()

    def _set_icon(self):
        self.setIcon(_icon("dots", tokens(self)["icon"]))

    def _prepare_menu(self):
        from ..menus import plate

        self._interacting = True
        t = tokens(self)
        plate.style(self._menu, t)
        for action in self._menu.actions():
            if not action.isSeparator():
                action.setIcon(_icon(action.menu_row.icon, t["err" if action.danger else "icon"]))

    def _menu_hidden(self):
        QTimer.singleShot(0, self._finish_menu)

    def _finish_menu(self):
        if self._menu.isVisible():
            return
        self._interacting = False
        if self._clear_pending:
            self.clearActions()
        pending, self._pending = self._pending, []
        for callback in pending:
            callback()

    def _chosen(self):
        callback = self.sender().callback
        if self._interacting:
            self._pending.append(callback)
            QTimer.singleShot(0, self._finish_menu)
        else:
            # A programmatic activation on a closed button has no popup to unwind.
            callback()

    def add(self, text, callback=None, icon=None, danger=False, separator_before=False):
        from ..menus.spec import Row

        if separator_before and self._menu.actions():
            self._menu.addSeparator()
        t = tokens(self)
        row = Row(str(len(self._menu.actions())), text, icon or ("trash" if danger else "tools"))
        act = self._menu.addAction(_icon(row.icon, t["err" if danger else "icon"]), text)
        act.menu_row = row
        act.danger = danger
        if callback is not None:
            act.callback = callback
            act.triggered.connect(self._chosen)
        return act

    def clearActions(self):  # noqa: N802
        self._clear_pending = self._menu.isVisible()
        if not self._clear_pending:
            self._menu.clear()

    def actionTexts(self):  # noqa: N802
        return [a.text() for a in self._menu.actions() if not a.isSeparator()]

    def showEvent(self, e):  # noqa: N802
        self._set_icon()
        super().showEvent(e)


# ---- SearchBox ----------------------------------------------------------------------------------------------------

class SearchBox(QLineEdit):
    """A search field with a leading magnifier, a clear button and a short delay: `changed(text)` fires once the
    user pauses typing (use `commit()` to fire at once)."""

    changed = pyqtSignal(str)

    def __init__(self, placeholder=None, delay_ms=180, parent=None):
        super().__init__(parent)
        self.setObjectName("CapSearch")
        self.setPlaceholderText(placeholder or tr("Search"))
        self.setClearButtonEnabled(True)
        self.setAccessibleName(tr("Search"))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(int(delay_ms))
        self._timer.timeout.connect(self.commit)
        self.textChanged.connect(lambda _t: self._timer.start())
        self._act = self.addAction(_icon("search", tokens(self)["icon"]), QLineEdit.ActionPosition.LeadingPosition)
        self.setMinimumHeight(32)

    def commit(self):
        self._timer.stop()
        self.changed.emit(self.text())

    def showEvent(self, e):  # noqa: N802
        self._act.setIcon(_icon("search", tokens(self)["icon"]))
        super().showEvent(e)

    def changeEvent(self, e):  # noqa: N802
        super().changeEvent(e)
        if e.type() == QEvent.Type.PaletteChange:
            self._act.setIcon(_icon("search", tokens(self)["icon"]))
