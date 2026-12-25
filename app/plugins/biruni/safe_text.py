"""Text that came from outside (names of layers, files and fields, addresses, error texts, what a phone or a team
member wrote) shown where Qt reads HTML. Without this "a < b" is cut there, and ``<img src=...>`` in a name loads that
picture, also from another computer's shared folder.

``bar_text``: a whole plain text for the message bar, which always reads HTML.
``outside``: one outside part put into a text that the program itself writes as markup (links keep working).
``shown``: a whole plain text for a tooltip, a QLabel or a message box, which read HTML only when the text looks like
it."""
import html

from qgis.PyQt.QtWidgets import QApplication


def outside(part):
    return html.escape(str(part)).replace("\n", "<br>")


def _latin_first(text):
    for ch in text:
        if ch.isalpha():
            return ch < "\u0590"
    return False


def bar_text(text):
    """``text`` as the message bar must be given it. A text that needs nothing is returned as it is."""
    text = str(text)
    turn = QApplication.isRightToLeft() and _latin_first(text)    # a line that begins in Latin still reads from the right
    if not turn and not any(c in text for c in "<&\n"):
        return text
    body = text.rstrip(chr(0x200f))                              # the mark that keeps the full stop in place stays last
    return f"<span>{chr(0x200f) if turn else ''}{outside(body)}</span>{text[len(body):]}"


def shown(text):
    """``text`` for a widget that guesses: unchanged without a "<", which every piece of markup needs."""
    text = str(text)
    return f"<span style='white-space:pre-wrap'>{html.escape(text)}</span>" if "<" in text else text
