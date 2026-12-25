"""Native attribute-table cell menus. The signal supplies a master-model index."""
import csv
import io

from qgis.core import QgsExpression, QgsProject, QgsVariantUtils
from qgis.gui import QgsAttributeTableModel, QgsAttributeTableView
from qgis.PyQt.QtWidgets import QApplication, QTableView

from ..i18n import tr
from ..ui_kit import safe
from ..version import APP_NAME
from . import plate
from .built import glyph, populate
from .classify import ActionCatalog
from .hook import EngineMenuHook, shift_pressed
from .host import host_for
from .spec import MenuSpec, Row, Section


STOCK = ActionCatalog({
    "select": ("", "Select All", ""), "zoom-in-area": ("", "Zoom to Feature", ""),
    "hand-stop": ("", "Pan to Feature", ""), "focus-2": ("", "Flash Feature", ""),
    "forms": ("", "Open Form…", ""),
}, ("QgsAttributeTableView", "QgsDualView"), {}, ())


class TableMenu(EngineMenuHook):
    def __init__(self, plugin):
        super().__init__(plugin.mw)
        self.host = host_for(plugin)
        self.host.owners["table"] = self
        app = QApplication.instance()
        app.focusWindowChanged.connect(self.window_changed)
        app.focusChanged.connect(self.focus_changed)
        self.scan(plugin.mw)

    def window_changed(self, window):
        if window:
            for widget in QApplication.topLevelWidgets():
                if widget.windowHandle() == window:
                    self.scan(widget)
                    break

    def scan(self, window):
        for view in window.findChildren(QTableView):
            self.attach(view)

    def focus_changed(self, old, new):
        # A docked table can receive focus without a change of top-level window.
        if isinstance(new, QTableView):
            self.attach(new)

    def attach(self, view):
        if view.inherits("QgsAttributeTableView") and not view.property("biruniCellMenu"):
            safe.cast(view, QgsAttributeTableView).willShowContextMenu.connect(self.context)
            view.setProperty("biruniCellMenu", True)

    def teardown(self):
        app = QApplication.instance()
        app.focusWindowChanged.disconnect(self.window_changed)
        app.focusChanged.disconnect(self.focus_changed)
        for view in app.allWidgets():
            if view.property("biruniCellMenu"):
                safe.cast(view, QgsAttributeTableView).willShowContextMenu.disconnect(self.context)
                view.setProperty("biruniCellMenu", None)
        self.host.owners.pop("table", None)
        super().teardown()
        self.deleteLater()

    def context(self, menu, index):
        if not index.isValid() or shift_pressed() or not index.model().inherits("QgsAttributeTableModel"):
            return
        model = safe.cast(index.model(), QgsAttributeTableModel)
        layer = model.layer()
        field = model.fieldIdx(index.column())
        if layer is None or not 0 <= field < len(layer.fields()):
            return
        self.ids = (layer.id(),)
        self.subject = layer.id(), model.rowToId(index.row()), layer.fields()[field].name()
        self.prepare(menu)

    def populate(self, menu):
        self.guard_native(menu)
        rows = (Row("equal", tr("Select all with this value"), "select", run="table.select", args=self.subject),
                Row("row", tr("Copy row as text"), "copy", run="table.copy", args=self.subject[:2]))
        stock = menu.actions()
        tokens = plate.colours(self.host.plugin.theme)
        for action in stock:
            menu.removeAction(action)
            if action.parent() is menu and not action.isSeparator() and action.icon().isNull():
                icon = STOCK.classify(action) or ("copy" if "(" in action.text() else "table")
                action.setIcon(glyph(icon, tokens))
        populate(menu, self.host, "table", MenuSpec((Section("", rows),)))
        menu.addSeparator()
        menu.addActions(stock)

    def feature(self, lid, fid):
        layer = QgsProject.instance().mapLayer(lid)
        if layer and layer.isValid():
            feature = layer.getFeature(fid)
            if feature.isValid():
                return layer, feature
        self.host.plugin.iface.messageBar().pushInfo(APP_NAME, tr("Layer no longer available."))
        return None, None

    def select(self, lid, fid, name):
        layer, feature = self.feature(lid, fid)
        if layer is None:
            return
        index = layer.fields().indexOf(name)
        if index < 0:
            self.host.plugin.iface.messageBar().pushInfo(APP_NAME, tr("Unavailable"))
            return
        expression = QgsExpression.createFieldEqualityExpression(name, feature[index], layer.fields()[index].type())
        layer.selectByExpression(expression)

    def copy(self, lid, fid):
        layer, feature = self.feature(lid, fid)
        if layer is not None:
            stream = io.StringIO()
            csv.writer(stream, dialect="excel-tab").writerow(
                "" if QgsVariantUtils.isNull(value) else value for value in feature.attributes())
            QApplication.clipboard().setText(stream.getvalue()[:-2])


def install(plugin):
    return TableMenu(plugin).teardown
