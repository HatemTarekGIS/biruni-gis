"""Pages of the engine's own windows that have no place in Biruni: user profiles, the raw list of advanced settings
(which warns that it can break the installation), and the pages of a map server that Biruni does not ship.

Nothing is removed from the window: the engine reads every page when the window is accepted, so only the entries in the
list at the side are hidden."""
from qgis.PyQt.QtCore import QModelIndex, QSortFilterProxyModel, Qt
from qgis.PyQt.QtWidgets import QGroupBox, QLineEdit, QListWidget, QStackedWidget, QTreeView, QTreeWidget

PAGES = frozenset({
    "QgsUserProfileOptionsWidgetBase", "QgsAdvancedSettingsWidgetBase",     # options
    "mProjOptsOWS",                                                        # project properties
    "mOptsPage_Server"})                                                   # layer properties
WINDOWS = frozenset({"QgsOptions", "QgsProjectProperties", "QgsVectorLayerProperties", "QgsRasterLayerProperties",
                     "QgsMeshLayerProperties", "QgsVectorTileLayerProperties", "QgsPointCloudLayerProperties",
                     "QgsTiledSceneLayerProperties"})
GONE = "biruniGone"


def _indexes(model, parent=QModelIndex()):
    """Every row of the tree that opens a page, in the order of the pages (a heading over others opens none)."""
    out = []
    for row in range(model.rowCount(parent)):
        index = model.index(row, 0, parent)
        if model.flags(index) & Qt.ItemFlag.ItemIsSelectable:
            out.append(index)
        out += _indexes(model, index)
    return out


def _hide_named(tree, names):
    model = tree.model()
    for row in range(model.rowCount()):
        index = model.index(row, 0)
        if index.data() in names:
            tree.setRowHidden(row, QModelIndex(), True)


def tidy(window, later=None):
    """Hide the pages of `window`. -> the number hidden. `later` runs after a search, which shows rows again."""
    if window.metaObject().className() not in WINDOWS:
        return 0
    stack = window.findChild(QStackedWidget, "mOptionsStackedWidget")
    if stack is None:
        return 0
    gone = [n for n in range(stack.count()) if stack.widget(n).objectName() in PAGES]
    tree = window.findChild(QTreeView, "mOptionsTreeView")
    side = window.findChild(QListWidget, "mOptionsListWidget")
    done = 0
    if tree is not None and tree.model() is not None:
        names = tree.property(GONE)
        if names is None:
            rows = _indexes(tree.model())
            if len(rows) != stack.count():       # another version of the engine: better every page than the wrong one
                return 0
            names = [rows[n].data() for n in gone]
            tree.setProperty(GONE, names)
            search = window.findChild(QLineEdit, "mSearchLineEdit")
            if search is not None and later is not None:
                search.textChanged.connect(later)
            if isinstance(tree.model(), QSortFilterProxyModel) and stack.currentIndex() in gone:
                tree.setCurrentIndex(tree.model().index(0, 0))
            for paths in window.findChildren(QTreeWidget, "mHelpPathTreeWidget"):
                box = paths.parentWidget()
                while box is not None and not isinstance(box, QGroupBox):
                    box = box.parentWidget()
                if box is not None:
                    box.hide()
        _hide_named(tree, names)
        done = len(names)
    elif side is not None and side.count() == stack.count():
        for n in gone:
            side.item(n).setHidden(True)
        done = len(gone)
        if stack.currentIndex() in gone:
            side.setCurrentRow(0)
    return done
