"""The shell of a redesigned panel: a dock with a header, a scrolling body and a footer, themed from the tokens."""
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtWidgets import (QDockWidget, QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget)

from .. import icons
from . import tokens as tk
from .draw import ElidedLabel, widget_font
from .qss import kit_qss
from .safe import Connections, Deferred, alive

MARGIN = 12      # body side margin
GAP = 8          # spacing between the things in the body
MIN_WIDTH = 300


class KitHeader(QFrame):
    """Glyph in a quiet tile, the object's name, one dim line under it (kind, count...)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("KitHeader")
        self._glyph = ""
        lay = QHBoxLayout(self)
        lay.setContentsMargins(MARGIN, 8, MARGIN, 8)
        lay.setSpacing(GAP + 4)
        self.tile = QFrame()
        self.tile.setObjectName("KitTile")
        self.tile.setFixedSize(32, 32)
        tl = QHBoxLayout(self.tile)
        tl.setContentsMargins(0, 0, 0, 0)
        self.icon = QLabel()
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tl.addWidget(self.icon)
        lay.addWidget(self.tile, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setSpacing(0)
        self.title = ElidedLabel()
        self.title.setObjectName("KitTitle")
        self.title.setFont(widget_font(self.title, delta=1.0, bold=True))
        self.subtitle = ElidedLabel()
        self.subtitle.setObjectName("Hint")
        text.addWidget(self.title)
        text.addWidget(self.subtitle)
        lay.addLayout(text, 1)

    def set_text(self, title=None, subtitle=None):
        if title is not None:
            self.title.set_full_text(title)
        if subtitle is not None:
            self.subtitle.set_full_text(subtitle)
            self.subtitle.setVisible(bool(subtitle))

    def set_glyph(self, glyph, t):
        self._glyph = glyph or ""
        self.tile.setVisible(bool(self._glyph))
        if self._glyph:
            ratio = self.devicePixelRatioF()
            self.icon.setPixmap(icons.icon(self._glyph, t["icon"]).pixmap(QSize(20, 20), ratio))

    def recolor(self, t):
        self.set_glyph(self._glyph, t)


class KitDock(QDockWidget):
    """objectName, title, a header (glyph, title, subtitle), a scrolling body and a footer.

    Put things in ``self.body`` (a QVBoxLayout) or with ``add``; the footer stays hidden until ``add_footer``.
    ``refresh_theme`` is found by the plugin on every theme change; ``shutdown`` removes the dock for good."""

    def __init__(self, plugin, object_name, title, glyph="", subtitle="", parent=None):
        mw = parent if parent is not None else plugin.iface.mainWindow()
        super().__init__(title, mw)
        self.plugin = plugin
        self._mw = mw
        self._name = object_name
        self._closed = False
        self.setObjectName(object_name)
        self.setMinimumWidth(MIN_WIDTH)
        self.setAllowedAreas(Qt.DockWidgetArea.LeftDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea)
        self._conns = Connections()
        self.later = Deferred(self)

        self.root = QWidget()
        self.root.setObjectName(object_name + "Root")
        col = QVBoxLayout(self.root)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.header = KitHeader()
        col.addWidget(self.header)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("KitScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body_widget = QWidget()
        self.body_widget.setObjectName("KitBody")
        self.body = QVBoxLayout(self.body_widget)
        self.body.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        self.body.setSpacing(GAP)
        self.scroll.setWidget(self.body_widget)
        col.addWidget(self.scroll, 1)
        self.footer_frame = QFrame()
        self.footer_frame.setObjectName("KitFooter")
        self.footer = QVBoxLayout(self.footer_frame)
        self.footer.setContentsMargins(MARGIN, GAP, MARGIN, GAP)
        self.footer.setSpacing(GAP)
        self.footer_frame.hide()
        col.addWidget(self.footer_frame)
        self.setWidget(self.root)

        self.set_header(glyph, title if (glyph or subtitle) else "", subtitle)
        self.refresh_theme()

    # ---- content -------------------------------------------------------------------------------------------
    def set_header(self, glyph=None, title=None, subtitle=None):
        """None keeps a part. A header with a glyph, a title or a subtitle is shown, an empty one is hidden."""
        t = tk.tokens(self.plugin)
        if glyph is not None:
            self.header.set_glyph(glyph, t)
        self.header.set_text(title, subtitle)
        h = self.header
        h.setVisible(bool(h._glyph or h.title.full_text() or h.subtitle.full_text()))

    def add(self, widget, stretch=0):
        self.body.addWidget(widget, stretch)
        return widget

    def add_footer(self, widget_or_layout):
        if isinstance(widget_or_layout, QWidget):
            self.footer.addWidget(widget_or_layout)
        else:
            self.footer.addLayout(widget_or_layout)
        self.footer_frame.show()

    def scroll_to_top(self):
        self.scroll.verticalScrollBar().setValue(0)

    # ---- theme and teardown --------------------------------------------------------------------------------
    def refresh_theme(self):
        if self._closed or not alive(self.root):
            return
        t = tk.tokens(self.plugin)
        qss = kit_qss(t, self._name + "Root")
        if self.root.styleSheet() != qss:
            self.root.setStyleSheet(qss)
        self.header.recolor(t)

    def shutdown(self):
        """Stops its timers, closes its connections, removes the dock from the window and deletes it."""
        if self._closed:
            return
        self._closed = True
        self.later.teardown()
        self._conns.close()
        mw = self._mw
        if alive(mw):
            try:
                mw.removeDockWidget(self)
            except RuntimeError:
                pass
        if not sip.isdeleted(self):
            self.hide()
            self.deleteLater()


def open_beside(plugin, dock):
    """Show a dock as a tab beside the Toolbox (or the Browser), the way the other right-hand panes open."""
    mw = plugin.iface.mainWindow()
    try:
        from ..commands import tab_beside

        tab_beside(mw, dock, getattr(plugin, "toolbox", None))
    except ImportError:
        if mw.dockWidgetArea(dock) == Qt.DockWidgetArea.NoDockWidgetArea:
            mw.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
    dock.show()
    dock.raise_()
