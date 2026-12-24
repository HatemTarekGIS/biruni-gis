"""Corners of the engine's windows that no stylesheet reaches, set when a window opens and again on a theme change:
the pages of text written as HTML with white and green of their own (a layer's Information page), the map canvases
of the coordinate-system chooser and the georeferencer (white), the log of a processing tool (red, brown and grey
that cannot be read on dark), the margins of a processing tool's window and the desk behind a print layout's page.

Nothing here keeps an engine object: every pass starts from the window it is given and leaves marks as plain
properties on widgets."""
import re

from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QBrush, QColor, QPalette, QTextCharFormat, QTextCursor
from qgis.PyQt.QtWidgets import QDialog, QGraphicsView, QTextBrowser, QWidget

from .theme import TOKENS

CANVASES = frozenset({"mAreaCanvas", "georefCanvas"})       # the preview of a coordinate system, the georeferencer's map
PROCESSING = "QgsProcessingDialogBase"          # the object name of the form inside a processing tool's window
LAYOUT = "QgsLayoutDesignerDialog"
INFO_VIEWS = frozenset({"teMetadataViewer"})
HELP_PAGE = "wvDetails"                          # the Plugin Manager's page
INKED = "biruniInked"

# the colours the engine writes into a page of HTML, and what each one is in Biruni
PAGE_INKS = {"#000000": "text", "#589632": "brass", "#93b023": "brass", "#729fcf": "accent", "#f9f9f9": "alt_base",
             "#f6f6f6": "window", "#dceb5c": "border"}
# the colours of a processing log: debug lines, warnings and errors
LOG_INKS = {"#777777": "text_dim", "#b85a20": "warning", "#ff0000": "danger"}
_KEYS = ("text", "brass", "accent", "alt_base", "window", "border", "base", "text_dim", "warning", "danger")
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")


def _mine():
    """Every colour of both themes among the keys above -> the key (so a page can follow a change of theme)."""
    out = {}
    for tokens in TOKENS.values():
        for key in _KEYS:
            out[tokens[key].lower()] = key
    return out


MINE = _mine()


def _alive(obj):
    return obj is not None and not sip.isdeleted(obj)


def recolour(html, t, inks):
    """`html` with the engine's colours in `inks` and the colours of either theme turned into the ones of `t`."""
    def put(m):
        low = m.group(0).lower()
        key = inks.get(low) or MINE.get(low)
        return t[key] if key else m.group(0)
    return _COLOUR.sub(put, html)


def ink_info(view, t):
    """A layer's Information page: white paper, black words and green headings, set by the engine's own style sheet.
    -> True when the page changed."""
    html = view.toHtml()
    new = recolour(html, t, {**PAGE_INKS, "#ffffff": "base"})
    if new.lower() == html.lower():            # the same colours, written in capitals or not
        return False
    bar = view.verticalScrollBar()
    where = bar.value()
    view.document().setDefaultStyleSheet("")
    view.setHtml(new)
    bar.setValue(where)
    return True


def ink_help_page(view, t):
    """The Plugin Manager's page writes the dark palette's colours into its words, also on a light window: the blocks
    go and the words take the theme's colour. Other colours (the red of a broken plugin) stay. -> True when changed."""
    html = view.toHtml()
    plain = {"#ffffff", "#000000", view.palette().color(QPalette.ColorRole.Text).name()}
    new = re.sub(r"\s*background-color:\s*#[0-9a-fA-F]{6};", "", html)
    new = re.sub(r"(?<![-\w])color:\s*(#[0-9a-fA-F]{6})",
                 lambda m: "color:" + t["text"] if m.group(1).lower() in plain else m.group(0), new)
    if new.lower() == html.lower():
        return False
    bar = view.verticalScrollBar()
    where = bar.value()
    view.document().setDefaultStyleSheet("")
    view.setHtml(new)
    bar.setValue(where)
    return True


def ink_log(view, t, start=0):
    """The lines of a processing log from character `start` on: the engine's red, brown and grey become Biruni's.
    -> the length of the document, to start from next time."""
    doc = view.document()
    end = doc.characterCount()
    if start >= end:
        return end
    chosen = {}
    block = doc.findBlock(max(start - 1, 0))
    while block.isValid() and block.position() < end:
        it = block.begin()
        while not it.atEnd():
            frag = it.fragment()
            brush = frag.charFormat().foreground()
            if brush.style() != Qt.BrushStyle.NoBrush:
                low = brush.color().name().lower()
                key = LOG_INKS.get(low) or MINE.get(low)
                if key and t[key].lower() != low:
                    chosen[frag.position()] = (frag.length(), t[key])
            it += 1
        block = block.next()
    if chosen:
        cur = QTextCursor(doc)
        cur.beginEditBlock()
        for pos, (length, colour) in chosen.items():
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(colour))
            cur.setPosition(pos)
            cur.setPosition(pos + length, QTextCursor.MoveMode.KeepAnchor)
            cur.mergeCharFormat(fmt)
        cur.endEditBlock()
    return doc.characterCount()


def desk(view, t):
    """The grey behind the pages of a print layout: a dark desk in a dark theme."""
    colour = QColor(t["base"] if t is TOKENS["dark"] else t["mid"])
    if view.backgroundBrush().color() != colour:
        view.setBackgroundBrush(QBrush(colour))


def dress(window, t, watch=None):
    """One pass over `window` (an engine window); `watch` gets every text view that fills itself later on."""
    if not _alive(window):
        return
    from qgis.gui import QgsMapCanvas

    name = window.metaObject().className()
    for canvas in window.findChildren(QgsMapCanvas):
        if canvas.objectName() in CANVASES and canvas.canvasColor() != QColor(t["base"]):
            canvas.setCanvasColor(QColor(t["base"]))
            canvas.refresh()
    for view in window.findChildren(QTextBrowser):
        if view.objectName() in INFO_VIEWS:
            ink_info(view, t)
            if watch is not None:
                watch(view)
        elif view.objectName() == HELP_PAGE:
            ink_help_page(view, t)
            if watch is not None:
                watch(view)
    form = window.findChild(QWidget, PROCESSING)
    if form is not None:
        _processing(form, window, t, watch)
    elif name == LAYOUT:
        for view in window.findChildren(QGraphicsView):
            if type(view).__name__ == "QgsLayoutView" or view.metaObject().className() == "QgsLayoutView":
                desk(view, t)


def _processing(form, window, t, watch):
    """The window of a processing tool: room around the form, and a readable log."""
    lay = form.layout()
    if lay is not None and not form.property("biruniSpaced"):
        form.setProperty("biruniSpaced", True)
        lay.setContentsMargins(14, 12, 14, 10)
        lay.setSpacing(8)
    for log in window.findChildren(QTextBrowser, "txtLog"):
        log.setProperty(INKED, ink_log(log, t, 0))
        if watch is not None:
            watch(log)


def again(window, t):
    """A text view filled or changed after the window opened: ink what is new."""
    if not _alive(window):
        return
    for view in window.findChildren(QTextBrowser):
        if view.objectName() in INFO_VIEWS:
            ink_info(view, t)
        elif view.objectName() == HELP_PAGE:
            ink_help_page(view, t)
        elif view.objectName() == "txtLog":
            view.setProperty(INKED, ink_log(view, t, int(view.property(INKED) or 0)))


def restyle_biruni(app_windows):
    """After a change of theme: a window of Biruni's own that has `refresh_theme` puts its colours on again.
    `app_windows`: the top-level widgets. -> the number that were refreshed."""
    done = 0
    for w in app_windows:
        if not isinstance(w, QDialog) or not _alive(w) or not type(w).__module__.startswith("biruni"):
            continue
        fn = getattr(w, "refresh_theme", None)
        if callable(fn):
            try:
                fn()
                done += 1
            except RuntimeError:      # a part of it was deleted while it closed
                pass
    return done

