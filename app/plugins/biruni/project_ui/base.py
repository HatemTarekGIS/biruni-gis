"""The shell and the small parts every window of the Project group shares.

KitDialog: header, body, footer, the kit stylesheet and a live theme switch. Mark and Finding: a status mark drawn from
the icons of resources/icons (never an emoji or a glyph) and a row that says one thing and offers at most one action."""
import time

from qgis.PyQt.QtCore import QEvent, QSize, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import i18n, icons, widgets
from ..ui_kit import safe, tokens as tk
from ..ui_kit.dialogs import fit_screen
from ..ui_kit.dock import KitHeader
from ..ui_kit.qss import kit_qss

LEVEL_ICON = {"ok": "check", "info": "info-circle", "warn": "alert-triangle", "bad": "alert-octagon",
              "na": "circle-dashed"}
LEVEL_TOKEN = {"ok": "success", "info": "info", "warn": "warning", "bad": "danger", "na": "text_dim"}
BANNER_KIND = {"ok": "success", "info": "info", "warn": "warning", "bad": "danger", "na": "info"}
FIRST, LAST = "⁨", "⁩"          # first-strong isolate: a name keeps its own direction inside any text


def N(text):
    """Marks a string for translation where it is written; it is translated where it is shown."""
    return text


def iso(text):
    """A name (a layer, a program, a person) that may be Latin or Arabic, kept apart from the words around it."""
    return FIRST + str(text) + LAST


def path_text(path):
    """A path as one left-to-right run that may break after a backslash instead of widening its window."""
    return "⁦" + str(path).replace("\\", "\\​") + LAST


def names_text(names, limit=6):
    """Names as a list for a sentence: each isolated, the Arabic comma in Arabic, an ellipsis when cut."""
    sep = "، " if i18n.is_rtl() else ", "
    shown = sep.join(iso(n) for n in list(names)[:limit])
    return shown + ("…" if len(names) > limit else "")


def tokens_for(plugin):
    """The theme tokens of the plugin; without a theme manager (a test, an early start) the ones of the palette."""
    if getattr(plugin, "theme", None) is not None:
        return tk.tokens(plugin)
    return dict(tk.ambient())


def main_window(plugin):
    try:
        return plugin.iface.mainWindow()
    except Exception:  # noqa: BLE001 - a plugin without a window (tests)
        return None


def label(text="", name="", wrap=True):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def button(text, name="Secondary", slot=None):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setAutoDefault(name == "Primary")
    if slot is not None:
        b.clicked.connect(slot)
    return b


def extra_qss(t, root):
    """What the kit stylesheet leaves out: lists, rows and the pages of a window."""
    r = f"#{root}"
    return f"""
{r} QFrame#Finding {{ background: transparent; border: none; border-bottom: 1px solid {t['border']}; }}
{r} QLabel#FindingTitle {{ font-weight: 600; color: {t['text']}; }}
{r} QLabel#FindingText {{ color: {t['text']}; }}
{r} QLabel#Value {{ font-weight: 600; color: {t['text']}; }}
{r} QTreeWidget, {r} QListWidget {{ background: {t['base']}; border: 1px solid {t['border']}; border-radius: 6px;
    outline: 0; }}
{r} QTreeWidget::item, {r} QListWidget::item {{ padding: 4px 2px; }}
{r} QTreeWidget::item:hover, {r} QListWidget::item:hover {{ background: {t['hover']}; }}
{r} QTreeWidget::item:selected, {r} QListWidget::item:selected {{ background: {t['accent_soft']}; color: {t['text']}; }}
{r} QScrollArea#Plain, {r} QWidget#PlainBody {{ background: transparent; border: none; }}
{r} QCheckBox {{ spacing: 8px; }}
{r} QFrame#Card QLabel {{ background: transparent; }}
{r} QTabWidget::pane {{ border: none; }}
{r} QLabel#Key {{ color: {t['text_dim']}; }}
"""


class Mark(QLabel):
    """A status mark: the icon of its level in the colour of its level. ok is a tick, info an i, warn a triangle,
    bad an octagon, na a dashed circle: each has its own shape, so no state rests on colour alone."""

    def __init__(self, level="info", size=18, parent=None):
        super().__init__(parent)
        self.level = level if level in LEVEL_ICON else "info"
        self._size = size
        self.setFixedSize(size + 2, size + 2)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.recolor()

    def set_level(self, level, tip=""):
        self.level = level if level in LEVEL_ICON else "info"
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.recolor()

    def recolor(self, t=None):
        t = t or tk.ambient(self)
        ic = icons.icon(LEVEL_ICON[self.level], t[LEVEL_TOKEN[self.level]])
        self.setPixmap(ic.pixmap(QSize(self._size, self._size), self.devicePixelRatioF()))

    def changeEvent(self, event):
        if event.type() == QEvent.Type.PaletteChange:
            self.recolor()
        super().changeEvent(event)


class Finding(QFrame):
    """One row: a mark, one sentence that says it, the details under it and, if there is something to do, one
    button. ``activated(key)`` is emitted by the button."""

    activated = pyqtSignal(str)

    def __init__(self, key, level, title, detail="", action="", caption="", tip="", bold=True, parent=None):
        super().__init__(parent)
        self.key = key
        self.level = level
        self.setObjectName("Finding")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 8, 4, 8)
        lay.setSpacing(10)
        self.mark = Mark(level)
        self.mark.setToolTip(tip)
        self.mark.setAccessibleName(tip)
        lay.addWidget(self.mark, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = label(title, "FindingTitle" if bold else "FindingText")
        col.addWidget(self.title)
        self.detail = label(detail, "Hint")
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail.setVisible(bool(detail))
        col.addWidget(self.detail)
        self.caption = label(caption, "Caption")
        self.caption.setVisible(bool(caption))
        col.addWidget(self.caption)
        lay.addLayout(col, 1)
        self.button = None
        if action:
            self.button = button(action, "Secondary", self._pressed)
            lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignTop)
        widgets.rtl_labels(self)

    def _pressed(self, _checked=False):
        self.activated.emit(self.key)

    def text(self):
        """Everything the row says, for the tests and for a screen reader."""
        return " ".join(t for t in (self.title.text(), self.detail.text(), self.caption.text()) if t)


class KitDialog(QDialog):
    """A window of the Project group. ``body`` is the column of the content, ``footer`` the row of buttons (Cancel
    or Close first, the one Primary button last). The kit stylesheet follows the theme of the plugin, also when the
    theme is switched while the window is open."""

    def __init__(self, plugin, name, title, glyph="", subtitle="", parent=None, width=520):
        super().__init__(parent if parent is not None else main_window(plugin))
        self.plugin = plugin
        self._name = name
        self._glyph = glyph
        self._released = False
        self._scrolls = False           # taller than the screen: the body scrolls (fit_screen)
        self._conns = safe.Connections()
        self.setObjectName(name)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.setSizeGripEnabled(False)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.header = KitHeader()
        self.header.set_text(title, subtitle)
        self.header.setVisible(bool(glyph or title))
        col.addWidget(self.header)
        self.body_widget = QWidget()
        self.body_widget.setObjectName("PlainBody")
        self.body = QVBoxLayout(self.body_widget)
        self.body.setContentsMargins(18, 14, 18, 14)
        self.body.setSpacing(10)
        col.addWidget(self.body_widget, 1)
        self.footer_frame = QFrame()
        self.footer_frame.setObjectName("KitFooter")
        self.footer = QHBoxLayout(self.footer_frame)
        self.footer.setContentsMargins(18, 10, 18, 10)
        self.footer.setSpacing(8)
        col.addWidget(self.footer_frame)
        tk.theme_listen(plugin, self.refresh_theme)

    # ---- content ---------------------------------------------------------------------------------------------
    def hint(self, text):
        lab = label(text, "Hint")
        self.body.addWidget(lab)
        return lab

    def section(self, text):
        from ..ui_kit.section import Section

        s = Section(text)
        self.body.addWidget(s)
        return s

    def foot(self, start=(), end=()):
        """Buttons of the footer: ``start`` at the reading start, ``end`` at the reading end (the Primary last)."""
        for w in start:
            self.footer.addWidget(w)
        self.footer.addStretch(1)
        for w in end:
            self.footer.addWidget(w)

    def finish(self):
        """Call at the end of the constructor: theme, reading direction, a size that holds the content."""
        self.refresh_theme()
        widgets.rtl_labels(self)
        self.fit()

    def fit(self):
        """Grow or shrink to what the window holds now; Qt does not do it for texts that wrap."""
        if self._scrolls:       # already as tall as the screen allows
            return
        lay = self.layout()
        lay.activate()
        self.resize(max(self.width(), self.minimumWidth()),
                    max(self.minimumSizeHint().height(), lay.totalHeightForWidth(max(self.width(), self.minimumWidth()))))
        self._scrolls = fit_screen(self)

    # ---- theme -----------------------------------------------------------------------------------------------
    def tokens(self):
        return tokens_for(self.plugin)

    def refresh_theme(self):
        if self._released or not safe.alive(self):
            return
        t = self.tokens()
        qss = kit_qss(t, self._name) + extra_qss(t, self._name)
        if self.styleSheet() != qss:
            self.setStyleSheet(qss)
        self.header.set_glyph(self._glyph, t)
        for m in self.findChildren(Mark):
            m.recolor(t)
        self.themed(t)

    def themed(self, t):
        """Where a window repaints what the stylesheet cannot."""

    # ---- teardown --------------------------------------------------------------------------------------------
    def release(self):
        """Stops what the window started. Safe to call twice."""
        if self._released:
            return
        self._released = True
        tk.theme_unlisten(self.plugin, self.refresh_theme)
        self._conns.close()
        from ..ui_kit.jobs import JobRunner

        for runner in self.findChildren(JobRunner):
            runner.teardown()
        self.stopped()

    def stopped(self):
        """Where a window stops its own timers and jobs."""

    def done(self, result):
        self.release()
        super().done(result)

    # ---- tests -----------------------------------------------------------------------------------------------
    def settle(self, timeout_ms=10000):
        """Run the event loop until the window's background jobs have ended (tests, and the first picture)."""
        from ..ui_kit.jobs import JobRunner

        end = time.monotonic() + timeout_ms / 1000.0
        while time.monotonic() < end:
            QApplication.processEvents()
            runners = self.findChildren(JobRunner)
            if not any(r.busy() or r.running() for r in runners):
                QApplication.processEvents()
                return True
            time.sleep(0.01)
        return False
