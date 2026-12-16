"""One focus hook, independent of the number of layers and open tables."""
import logging

from qgis.core import QgsProject, QgsSettings
from qgis.PyQt.QtCore import QObject
from qgis.PyQt.QtWidgets import QApplication

from ..ui_kit import safe, tokens
from . import aliases, nulls

LOG = logging.getLogger(__name__)


class Watch(QObject):
    def __init__(self, plugin):
        super().__init__(plugin.iface.mainWindow())
        self.plugin = plugin
        self.closed = False
        self.failures = 0
        self.looks = set()
        self.links = safe.Connections()
        self.settings = QgsSettings()
        nulls.apply(self.settings)
        self.links.connect(QgsProject.instance().layersAdded, self.added)
        self.links.connect(QApplication.instance().focusChanged, self.focus)
        tokens.theme_listen(plugin, self.refresh)

    def added(self, layers):
        if self.closed:
            return
        for layer in layers:
            try:
                aliases.apply(layer)
            except Exception:
                LOG.exception("Could not set attribute table defaults")

    def focus(self, previous, widget):
        if self.closed or self.failures >= 3:
            return
        for _ in range(9):
            if not safe.alive(widget):
                return
            if widget.objectName().startswith("QgsAttributeTableDialog/"):
                if not widget.property("biruniTableLook"):
                    self.dress(widget)
                return
            widget = widget.parentWidget()

    def dress(self, widget):
        look = None
        widget.setProperty("biruniTableLook", True)
        try:
            from .look import TableLook
            look = TableLook(widget, self.plugin)
            look.install()
            self.looks.add(look)
            look.destroyed.connect(self.retire)
        except Exception as exc:
            self.failures += 1
            LOG.warning("Attribute table styling failed: %s", exc)
            if safe.alive(look):
                look.teardown()
            widget.setProperty("biruniTableLook", "failed")

    def retire(self):
        if not self.closed:
            self.looks = {look for look in self.looks if safe.alive(look)}

    def refresh(self):
        if self.closed:
            return
        nulls.apply(self.settings)
        for look in list(self.looks):
            if safe.alive(look):
                look.refresh()

    def teardown(self):
        if self.closed or not safe.alive(self):
            return
        self.closed = True
        self.links.close()
        tokens.theme_unlisten(self.plugin, self.refresh)
        for look in list(self.looks):
            if safe.alive(look):
                look.teardown()
        self.looks.clear()
        self.deleteLater()
