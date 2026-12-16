"""The message bar in Biruni's colours: a calm tint with a bar at the reading start, instead of the engine's bright
yellow, the same in light and dark. The engine writes its stylesheet on the bar for every message it shows; ours is
written right after it."""
from qgis.core import Qgis
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt
from qgis.PyQt.QtWidgets import QProgressBar, QTextEdit, QToolButton

from . import icons

KINDS = {Qgis.MessageLevel.Info: "info", Qgis.MessageLevel.NoLevel: "info", Qgis.MessageLevel.Warning: "warning",
         Qgis.MessageLevel.Critical: "danger", Qgis.MessageLevel.Success: "success"}


def bar_qss(kind, t, rtl):
    tone, side, other = t[kind], *(("right", "left") if rtl else ("left", "right"))
    return f"""
QgsMessageBar {{ background: {t[kind + '_soft']}; border: none; border-bottom: 1px solid {t['border']};
    border-{side}: 4px solid {tone}; border-{other}: none; }}
QLabel, QTextEdit {{ color: {t['text']}; background: transparent; }}
QLabel#mItemCount {{ color: {t['text_dim']}; }}
QPushButton {{ background: {t['panel']}; color: {t['text']}; border: 1px solid {t['control_border']}; border-radius: 6px;
    padding: 3px 12px; }}
QPushButton:hover {{ background: {t['hover']}; }}
QPushButton:pressed {{ background: {t['pressed']}; }}
QProgressBar#mCountdown {{ border: 1px solid {t['border']}; border-radius: 3px; background: transparent; }}
QProgressBar#mCountdown::chunk {{ background: {t['scroll']}; }}
"""


class BarLook(QObject):
    """Dresses one message bar; a child of it."""

    def __init__(self, plugin, bar):
        super().__init__(bar)
        self.plugin, self.bar = plugin, bar
        bar.widgetAdded.connect(self.dress)

    def dress(self, _item=None):
        item = self.bar.currentItem()
        if item is None:
            return
        t = self.plugin.theme.tokens()
        rtl = self.bar.layoutDirection() == Qt.LayoutDirection.RightToLeft
        self.bar.setStyleSheet(bar_qss(KINDS.get(item.level(), "info"), t, rtl))
        count = self.bar.findChild(QProgressBar, "mCountdown")
        if count is not None and count.styleSheet():
            count.setStyleSheet("")      # the engine's has a pause sign in its own colours
            count.setFixedHeight(5)
        for button in self.bar.findChildren(QToolButton, options=Qt.FindChildOption.FindDirectChildrenOnly):
            button.setIcon(icons.icon("x", t["icon"]))
        text = item.findChild(QTextEdit, "textEdit")
        if text is not None:    # "Biruni: " at the start made an Arabic message run from the left
            opt = text.document().defaultTextOption()
            opt.setTextDirection(self.bar.layoutDirection())
            text.document().setDefaultTextOption(opt)

    def off(self):
        if not sip.isdeleted(self.bar):
            self.bar.widgetAdded.disconnect(self.dress)
            self.bar.setStyleSheet("")


def install(plugin):
    look = BarLook(plugin, plugin.iface.messageBar())
    plugin.theme.on_change(look.dress)

    def undo():
        if look.dress in plugin.theme._listeners:
            plugin.theme._listeners.remove(look.dress)
        look.off()

    look.dress()
    return undo
