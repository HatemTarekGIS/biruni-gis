"""One line at the top of an old panel: "Part of: <door> - What is shared now" (lane A; plan section 11.3).

Added from outside, by the panel's object name; the old panel's file is not touched. It is a child of the panel, so it
goes when the panel goes. Imports nothing but the words."""
import logging

from qgis.PyQt.QtCore import QEvent, Qt, QTimer
from qgis.PyQt.QtWidgets import (QBoxLayout, QFrame, QLabel, QScrollArea, QStackedWidget, QWidget)

from ...i18n import tr
from ...ui_kit import tokens as tk
from ...ui_kit.flow import FlowLayout
from .. import words
from .door_page import KeyButton, directed

_log = logging.getLogger("biruni.sharing")
NAME = "BiruniSharingStrip"


class Strip(QFrame):
    """The line. It colours itself from the palette, so it follows the theme inside any panel."""

    def __init__(self, plugin, door, parent=None):
        super().__init__(parent)
        self.plugin, self.door = plugin, door
        self.setObjectName(NAME)
        self._qss = ""
        flow = FlowLayout(self, 6, 2)
        flow.setContentsMargins(6, 3, 6, 3)
        self.part = QLabel(directed(tr("Part of:")))
        self.part.setObjectName("StripText")
        flow.addWidget(self.part)
        self.door_link = self._link(words.door(door)[0], "door")
        flow.addWidget(self.door_link)
        dot = QLabel("\u00b7")
        dot.setObjectName("StripText")
        flow.addWidget(dot)
        self.list_link = self._link(tr("What is shared now"), "shared")
        flow.addWidget(self.list_link)
        self._paint()

    def _link(self, text, action):
        b = KeyButton(text, self.door, action, "StripLink")
        b.picked.connect(self._open)
        return b

    def _open(self, door, action):
        from .. import open as open_panel

        open_panel(self.plugin, "shared" if action == "shared" else door)

    def _paint(self):
        t = tk.ambient()
        qss = (f"#{NAME} {{ background: {t['accent_soft']}; border: none; border-radius: 4px; }}"
               f"#{NAME} QLabel#StripText {{ color: {t['text_dim']}; background: transparent; }}"
               f"#{NAME} QPushButton#StripLink {{ background: transparent; border: 1px solid transparent; "
               f"border-radius: 3px; padding: 0 2px; color: {t['text']}; text-decoration: underline; }}"
               f"#{NAME} QPushButton#StripLink:focus {{ border-color: {t['accent']}; }}")
        if qss != self._qss:
            self._qss = qss
            self.setStyleSheet(qss)

    def changeEvent(self, event):   # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange) and self._qss:
            QTimer.singleShot(0, self._paint)


def _layouts(dock):
    """The vertical layouts that get the line: one, or for the team room one for each of its two pages."""
    body = getattr(dock, "body", None)
    if isinstance(body, QBoxLayout):              # a KitDock
        return [body]
    widget = dock.widget()
    if widget is None:
        return []
    widgets = [widget]
    if dock.objectName() == "BiruniTeam":
        stack = widget if isinstance(widget, QStackedWidget) else widget.findChild(QStackedWidget)
        if stack is not None:
            widgets = [stack.widget(i) for i in range(stack.count())]
    out = []
    for w in widgets:
        if isinstance(w, QScrollArea):
            w = w.widget()
        layout = w.layout() if isinstance(w, QWidget) else None
        if (isinstance(layout, QBoxLayout)
                and layout.direction() in (QBoxLayout.Direction.TopToBottom, QBoxLayout.Direction.BottomToTop)):
            out.append(layout)
        else:
            return []
    return out


def attach(plugin, dock, door):
    """Add the line to the dock from outside. -> False when this dock cannot take it."""
    try:
        if dock is None:
            return False
        layouts = _layouts(dock)
        if not layouts:
            return False
        for layout in layouts:
            host = layout.parentWidget()
            if host is not None and host.findChild(Strip, NAME, Qt.FindChildOption.FindDirectChildrenOnly):
                continue
            layout.insertWidget(0, Strip(plugin, door))
        return True
    except Exception:  # noqa: BLE001 - an old panel is never broken by the line
        _log.exception("sharing: the line could not be added")
        return False
