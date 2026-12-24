"""The look of the windows about coordinate systems, from the theme's colours, and kept through a live switch."""
from qgis.PyQt.QtCore import QEvent, Qt
from qgis.PyQt.QtWidgets import QDialog, QLabel

from ..ui_kit import tokens
from ..ui_kit.qss import kit_qss
from ..widgets import rtl_labels, set_qss


def qss(t, root):
    r = f"#{root}"
    return kit_qss(t, root) + f"""
QDialog{r} {{ background: {t['base']}; }}
{r} QWidget#Plain, {r} QScrollArea#Plain {{ background: transparent; border: none; }}
{r} QFrame#CrsCard {{ background: {t['base']}; border: 1px solid {t['border']}; border-radius: 8px; }}
{r} QFrame#CrsCard:hover {{ background: {t['hover']}; }}
{r} QFrame#CrsCard:focus {{ border: 1px solid {t['accent']}; }}
{r} QFrame#CrsCard[selected="true"] {{ background: {t['accent_soft']}; border: 2px solid {t['accent']}; }}
{r} QFrame#CrsCard QLabel {{ background: transparent; }}
{r} QLabel#Name {{ font-weight: 700; color: {t['text']}; }}
{r} QLabel#Line {{ color: {t['text_dim']}; }}
{r} QLabel#Outside {{ color: {t['danger']}; font-weight: 600; }}
{r} QLabel#Good {{ color: {t['success']}; }}
{r} QLabel#Body {{ color: {t['text']}; }}
{r} QPushButton#Tab {{ text-align: center; background: {t['base']}; color: {t['text']};
    border: 1px solid {t['border']}; border-radius: 8px; padding: 7px 12px; }}
{r} QPushButton#Tab:checked {{ background: {t['accent_soft']}; border: 2px solid {t['accent']}; font-weight: 700; }}
{r} QPushButton#Tab:disabled {{ color: {t['text_disabled']}; }}
{r} QPushButton#Link {{ background: transparent; border: none; color: {t['accent']}; padding: 3px 2px;
    min-height: 0; text-decoration: underline; }}
{r} QPushButton#Link:hover {{ color: {t['accent_hover']}; }}
{r} QPushButton#Link:disabled {{ color: {t['text_disabled']}; }}
{r} QCheckBox {{ color: {t['text']}; }}
"""


def start_labels(root):
    rtl_labels(root)


class ThemedDialog(QDialog):
    """A dialog that takes the theme's colours, also when the theme changes while it is open."""

    ROOT = "BiruniCrsWindow"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName(self.ROOT)
        self._styling = False

    def restyle(self):
        if self._styling:
            return
        self._styling = True
        try:
            set_qss(self, qss(tokens.ambient(), self.ROOT))
            for widget in self.findChildren(QLabel):
                widget.update()
            self.themed()
        finally:
            self._styling = False

    def themed(self):
        """For icons drawn in a theme colour."""

    def changeEvent(self, event):
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            self.restyle()
        super().changeEvent(event)


def wrapped(text="", name="Line", parent=None):
    label = QLabel(text, parent)
    label.setObjectName(name)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return label
